from django.urls import reverse
from rest_framework import status

from detection.models import Model
from evaluation.models import ModelScore

from .test_scoring import ScoringTestCase


class ActivationTests(ScoringTestCase):
    """Activating a model when another is active."""

    def setUp(self):
        super().setUp()
        self.active = self.make_model("active", is_active=True)

    def activate(self, model=None, **data):
        return self.client.post(
            reverse("model-set-active", args=[(model or self.model).pk]),
            data,
            format="json",
        )

    def score(self, model, *phrases):
        self.marks = {"OPERATIONAL": phrases}
        self.request_score(model)

    def score_both(self, *, active, model):
        self.control_document(
            "Seen on Beat 14. Log MP-88 closed.", ["Beat 14", "MP-88"]
        )
        self.score(self.active, *active)
        self.score(self.model, *model)

    def assertActivated(self, response, model=None):
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            Model.objects.get(is_active=True), model or self.model
        )

    def assertNeedsConfirming(self, response):
        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)
        self.assertEqual(Model.objects.get(is_active=True), self.active)
        return response.data["comparison"]

    def test_worse_on_any_figure_needs_confirming(self):
        for description, active, model, worse in (
            # Every highlight is touched, but less of one is marked.
            (
                "misses more",
                ["Beat 14", "MP-88"],
                ["Beat", "MP-88"],
                ["missed"],
            ),
            # Beat 14 (6 characters) for part of each highlight (2 + 2).
            (
                "misses fewer characters but more highlights",
                ["14", "88"],
                ["Beat 14"],
                ["highlights_missed"],
            ),
            (
                "marks more wrongly",
                ["Beat 14"],
                ["Beat 14", "MP-88", "closed"],
                ["wrongly_marked"],
            ),
            (
                "marks nothing",
                ["Beat 14", "MP-88"],
                [],
                ["missed", "highlights_missed"],
            ),
        ):
            with self.subTest(description):
                self.score_both(active=active, model=model)

                comparison = self.assertNeedsConfirming(self.activate())

                self.assertEqual(comparison["worse"], worse)
                self.assertEqual(comparison["not_comparable"], "")
                self.assertEqual(comparison["model"]["name"], "model-a")
                self.assertEqual(comparison["active"]["name"], "active")
                for compared in ("model", "active"):
                    figures = comparison[compared]["figures"]
                    self.assertEqual(figures["highlights"], 2)
                    self.assertEqual(figures["documents"], 1)

                self.assertActivated(self.activate(confirm=True))

            self.activate(self.active, confirm=True)
            self.reset_control_set()

    def reset_control_set(self):
        ModelScore.objects.all().delete()
        for listed in self.client.get(reverse("control-document-list")).data:
            self.client.delete(
                reverse("control-document-detail", args=[listed["id"]])
            )

    def test_no_worse_on_any_figure_activates_straight_away(self):
        for description, active, model in (
            ("better", ["Beat 14"], ["Beat 14", "MP-88"]),
            ("the same", ["Beat 14"], ["Beat 14"]),
        ):
            with self.subTest(description):
                self.score_both(active=active, model=model)

                self.assertActivated(self.activate())

            self.activate(self.active, confirm=True)
            self.reset_control_set()

    def test_models_that_cannot_be_compared_need_confirming(self):
        self.control_document("Seen on Beat 14.", ["Beat 14"])

        comparison = self.assertNeedsConfirming(self.activate())
        self.assertIn("Neither model", comparison["not_comparable"])
        self.assertIsNone(comparison["model"]["figures"])

        self.score(self.model, "Beat 14")
        comparison = self.assertNeedsConfirming(self.activate())
        self.assertIn("active doesn't have", comparison["not_comparable"])
        self.assertEqual(comparison["worse"], [])

        self.score(self.active)
        self.control_document("Another one.")
        self.score(self.active)
        comparison = self.assertNeedsConfirming(self.activate())
        self.assertIn("model-a doesn't have", comparison["not_comparable"])
        self.assertTrue(comparison["model"]["figures"]["out_of_date"])

        self.queue.side_effect = None
        self.request_score()
        comparison = self.assertNeedsConfirming(self.activate())
        self.assertIn("in progress", comparison["not_comparable"])

        self.assertActivated(self.activate(confirm=True))

    def test_nothing_to_compare_activates_straight_away(self):
        with self.subTest("no control set"):
            self.assertActivated(self.activate())

        self.control_document("Seen on Beat 14.", ["Beat 14"])
        with self.subTest("already active"):
            self.assertActivated(self.activate())

        with self.subTest("no active model"):
            Model.objects.update(is_active=False)
            self.assertActivated(self.activate())

    def test_only_true_confirms(self):
        self.control_document("Seen on Beat 14.", ["Beat 14"])

        for value in (False, "", "false", None):
            with self.subTest(value=value):
                self.assertNeedsConfirming(self.activate(confirm=value))

    def test_editing_a_model_cannot_activate_it(self):
        url = reverse("model-detail", args=[self.model.pk])

        for method in (self.client.patch, self.client.put):
            method(url, {"name": "model-a", "is_active": True}, format="json")
            self.model.refresh_from_db()
            self.assertFalse(self.model.is_active)

        self.client.patch(
            reverse("model-detail", args=[self.active.pk]),
            {"is_active": False},
            format="json",
        )
        self.assertEqual(Model.objects.get(is_active=True), self.active)

        self.client.post(
            reverse("model-list-create"),
            {"name": "new", "is_active": True},
            format="json",
        )
        self.assertEqual(Model.objects.get(is_active=True), self.active)
