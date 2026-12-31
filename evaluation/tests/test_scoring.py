import json
import shutil
import tempfile
from datetime import timedelta
from unittest.mock import patch

from auditlog.models import LogEntry
from django.conf import settings
from django.urls import reverse
from django.utils import timezone
from rest_framework import status

from detection.loader import SpanCatModelManager
from detection.models import Model
from evaluation.models import ControlDocument, ModelScore
from evaluation.tasks import score_model
from training.models import TrainingControl

from .test_control_documents import ControlDocumentTestCase

LIST_URL = reverse("model-list-create")

PASSAGE = "Enquiries are continuing with partner agencies about the address"


class ScoringTestCase(ControlDocumentTestCase):
    """
    Scores models through the API, with the task run on the spot.

    ``self.marks`` is what the model marks: {label: [phrases]}, wherever each
    phrase is in a document.
    """

    def setUp(self):
        super().setUp()
        self.marks = {}
        self.model = self.make_model("model-a")
        self.load = self.patch(
            "evaluation.tasks.load_spancat_model",
            side_effect=lambda path: path,
        )
        self.patch(
            "evaluation.tasks.extract_with_spancat", side_effect=self.extract
        )
        self.recycle = self.patch(
            "evaluation.tasks.worker_memory.recycle_this_worker"
        )
        self.queue = self.patch(
            "evaluation.tasks.async_task",
            side_effect=lambda _, *score_ids: score_model(*score_ids),
        )

    def patch(self, target, **kwargs):
        patcher = patch(target, **kwargs)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def make_model(self, name, **fields):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        return Model.objects.create(name=name, path=folder, **fields)

    def extract(self, nlp, text):
        return [
            {
                "label": label,
                "start_char": text.index(phrase),
                "end_char": text.index(phrase) + len(phrase),
            }
            for label, phrases in self.marks.items()
            for phrase in phrases
            if phrase in text
        ]

    def control_document(self, text, operational=(), third_party=()):
        return ControlDocument.objects.create(
            name="log.docx",
            original_file="control_docs/log.docx",
            extracted_text=text,
            highlights=[
                [text.index(phrase), text.index(phrase) + len(phrase), label]
                for label, phrases in (
                    ("OPERATIONAL", operational),
                    ("THIRD_PARTY", third_party),
                )
                for phrase in phrases
            ],
        )

    def request_score(self, model=None):
        return self.client.post(
            reverse("model-score", args=[(model or self.model).pk])
        )

    def control_score(self, model=None):
        name = (model or self.model).name
        listed = self.client.get(LIST_URL).data
        return next(m for m in listed if m["name"] == name)["control_score"]

    def scored(self, *operational, **other):
        """The figures once the model has marked these phrases."""
        self.marks = {"OPERATIONAL": operational, **other}
        self.assertEqual(
            self.request_score().status_code, status.HTTP_202_ACCEPTED
        )
        score = self.control_score()
        self.assertEqual(score["status"], "succeeded", score["error"])
        return score["figures"]

    def assertFigures(self, found, *, missed, highlights, wrong):
        for key, expected in (("missed", missed), ("wrongly_marked", wrong)):
            if expected is None:
                self.assertIsNone(found[key], key)
            else:
                self.assertAlmostEqual(found[key], expected, msg=key)
        self.assertEqual(
            (found["highlights_missed"], found["highlights"]), highlights
        )


class FiguresTests(ScoringTestCase):
    def test_one_highlight(self):
        # Letters and digits: "Beat 14" has 6, "at" 2, "Beat" 4, "noon" 4.
        self.control_document("Seen on Beat 14 at noon.", ["Beat 14"])

        for description, marked, expected in (
            ("exact", ["Beat 14"], (0, (0, 1), 0)),
            ("spaces and punctuation", [" Beat 14 "], (0, (0, 1), 0)),
            ("one word too long", ["Beat 14 at"], (0, (0, 1), 2 / 8)),
            ("partial", ["Beat"], (2 / 6, (0, 1), 0)),
            ("somewhere else", ["noon"], (1, (1, 1), 1)),
            ("overlapping spans", ["Beat 14", "14 at"], (0, (0, 1), 2 / 8)),
            ("nothing marked", [], (1, (1, 1), None)),
        ):
            with self.subTest(description):
                missed, highlights, wrong = expected
                self.assertFigures(
                    self.scored(*marked),
                    missed=missed,
                    highlights=highlights,
                    wrong=wrong,
                )

    def test_a_long_passage_does_not_hide_missed_references(self):
        references = ["MP-1", "MP-2", "MP-3"]
        self.control_document(
            f"{PASSAGE}. MP-1. MP-2. MP-3.", [PASSAGE, *references]
        )

        found = self.scored(PASSAGE)

        self.assertLess(found["missed"], 0.2)
        self.assertEqual(found["highlights_missed"], 3)
        self.assertEqual(found["highlights"], 4)

    def test_only_operational_data_is_scored(self):
        self.control_document(
            "Kyle Bexley seen on Beat 14.", ["Beat 14"], ["Kyle Bexley"]
        )

        ignored = self.scored("Beat 14", THIRD_PARTY=["seen"])
        self.assertFigures(ignored, missed=0, highlights=(0, 1), wrong=0)

        mislabelled = self.scored("Beat 14", "Kyle Bexley")
        self.assertFigures(
            mislabelled, missed=0, highlights=(0, 1), wrong=10 / 16
        )

    def test_a_document_with_no_highlights(self):
        self.control_document("Nothing to withhold here.")

        self.assertFigures(
            self.scored(), missed=None, highlights=(0, 0), wrong=None
        )
        self.assertFigures(
            self.scored("Nothing"), missed=None, highlights=(0, 0), wrong=1
        )

    def test_figures_are_totals_not_averages(self):
        self.control_document("Beat 14 was quiet.", ["Beat 14"])
        self.control_document(f"{PASSAGE}.", [PASSAGE])
        passage_length = sum(c.isalnum() for c in PASSAGE)

        found = self.scored(PASSAGE)

        self.assertEqual(found["documents"], 2)
        self.assertFigures(
            found,
            missed=6 / (6 + passage_length),
            highlights=(1, 2),
            wrong=0,
        )


class RecordingScoresTests(ScoringTestCase):
    def setUp(self):
        super().setUp()
        self.document = self.control_document("On Beat 14.", ["Beat 14"])

    def test_the_model_asked_for_is_scored_not_the_active_one(self):
        active = self.make_model("active", is_active=True)

        self.scored("Beat 14")

        self.load.assert_called_once_with(self.model.path)
        self.assertIsNone(self.control_score(active)["figures"])
        with patch(
            "detection.loader.load_spancat_model",
            side_effect=lambda path: path,
        ):
            self.assertEqual(SpanCatModelManager().get_model(), active.path)

    def test_the_worker_restarts_afterwards(self):
        self.scored()

        self.recycle.assert_called_once_with()

    def test_scoring_again_keeps_the_earlier_score_and_shows_the_latest(self):
        self.scored()
        found = self.scored("Beat 14")

        self.assertEqual(found["missed"], 0)
        self.assertEqual(ModelScore.objects.count(), 2)

    def test_a_score_holds_counts_and_names_but_no_text(self):
        self.scored("Beat 14")

        [counted] = ModelScore.objects.get().documents
        self.assertEqual(
            counted,
            {
                "id": str(self.document.pk),
                "name": "log.docx",
                "highlighted_characters": 6,
                "marked_characters": 6,
                "correct_characters": 6,
                "highlights": 1,
                "highlights_missed": 0,
            },
        )

    def test_a_changed_control_set_makes_scores_out_of_date(self):
        self.assertFalse(self.scored()["out_of_date"])

        added = self.control_document("Another one.")
        self.assertTrue(self.control_score()["figures"]["out_of_date"])

        added.delete()
        self.assertFalse(self.control_score()["figures"]["out_of_date"])

        self.document.delete()
        self.control_document("On Beat 14.")
        self.assertTrue(self.control_score()["figures"]["out_of_date"])

        ControlDocument.objects.all().delete()
        self.control_document("On Beat 14.", ["Beat 14"])
        self.assertFalse(self.control_score()["figures"]["out_of_date"])

    def test_a_failure_shows_a_reason_without_document_text(self):
        self.scored("Beat 14")
        self.load.side_effect = ValueError("could not align 'On Beat 14.'")

        with self.assertLogs("evaluation", "ERROR") as logs:
            self.request_score()

        score = self.control_score()
        self.assertEqual(score["status"], "failed")
        self.assertIn("ValueError", score["error"])
        # The earlier figures are still the latest there are.
        self.assertEqual(score["figures"]["missed"], 0)
        self.assertIn("in _score", logs.output[0])
        recorded = json.dumps(
            [score["error"], logs.output, list(LogEntry.objects.values())],
            default=str,
        )
        self.assertNotIn("Beat 14", recorded)

    def test_other_reasons_for_failing(self):
        for description, error, reason in (
            ("host memory", MemoryError(), "Ran out of memory."),
            (
                "GPU memory",
                type("OutOfMemoryError", (RuntimeError,), {})(),
                "Ran out of memory.",
            ),
        ):
            with self.subTest(description):
                self.load.side_effect = error
                with self.assertLogs("evaluation", "ERROR"):
                    self.request_score()
                self.assertEqual(self.control_score()["error"], reason)

        shutil.rmtree(self.model.path)
        self.request_score()
        self.assertIn("files are missing", self.control_score()["error"])

    def test_one_left_behind_by_a_killed_worker_shows_as_failed(self):
        now, minute = timezone.now(), timedelta(minutes=1)
        run_limit = timedelta(seconds=settings.Q_CLUSTER["timeout"])
        # A queued one may only be waiting its turn, so it gets longer.
        wait_limit = timedelta(seconds=settings.Q_CLUSTER["retry"])
        waited, waited_too_long = (
            now - wait_limit + minute,
            now - wait_limit - minute,
        )
        ran, ran_too_long = now - run_limit + minute, now - run_limit - minute
        score = ModelScore.objects.create(model=self.model)
        for state, created, started, shown in (
            ("queued", waited, None, "queued"),
            ("queued", waited_too_long, None, "failed"),
            # Its own time counts, not the time it spent in the queue.
            ("running", waited_too_long, ran, "running"),
            ("running", waited_too_long, ran_too_long, "failed"),
        ):
            with self.subTest(state=state, shown=shown):
                ModelScore.objects.filter(pk=score.pk).update(
                    status=state, created_at=created, started_at=started
                )
                found = self.control_score()
                self.assertEqual(found["status"], shown)
                self.assertEqual(bool(found["error"]), shown == "failed")

        self.assertEqual(
            self.request_score().status_code, status.HTTP_202_ACCEPTED
        )

    def test_a_task_delivered_twice_only_scores_once(self):
        self.scored()

        score_model(str(ModelScore.objects.get().pk))

        self.load.assert_called_once()

    def test_a_model_deleted_while_it_is_scored(self):
        def delete_then_load(path):
            Model.objects.all().delete()
            return path

        self.load.side_effect = delete_then_load

        self.queue.side_effect = None
        self.request_score()
        score_model(str(ModelScore.objects.get().pk))

        self.assertFalse(ModelScore.objects.exists())


class RequestingScoresTests(ScoringTestCase):
    def assertRefused(self, code, reason):
        response = self.request_score()
        self.assertEqual(response.status_code, code)
        self.assertIn(reason, response.data["detail"])
        self.load.assert_not_called()

    def test_without_a_control_set_there_is_nothing_to_show_or_score(self):
        self.assertIsNone(self.control_score())
        self.assertRefused(400, "no control documents")

    def test_a_model_that_has_not_been_scored(self):
        self.control_document("On Beat 14.")

        self.assertEqual(
            self.control_score(),
            {
                "status": None,
                "error": "",
                "figures": None,
                "whole_process": None,
            },
        )

    def test_refused_while_training_is_live(self):
        self.control_document("On Beat 14.")
        TrainingControl.get()
        TrainingControl.objects.update(heartbeat_at=timezone.now())

        self.assertRefused(409, "training run is in progress")

    def test_training_that_starts_first_stops_a_queued_score(self):
        self.control_document("On Beat 14.")
        self.queue.side_effect = None
        self.request_score()
        TrainingControl.get()
        TrainingControl.objects.update(heartbeat_at=timezone.now())

        score_model(str(ModelScore.objects.get().pk))

        self.assertIn("training run", self.control_score()["error"])
        self.load.assert_not_called()

    def test_refused_while_already_being_scored(self):
        self.control_document("On Beat 14.")
        self.queue.side_effect = None
        self.assertEqual(
            self.request_score().data["control_score"]["status"], "queued"
        )

        self.assertRefused(409, "already being scored")
        self.assertEqual(ModelScore.objects.count(), 1)

    def test_administrators_only(self):
        self.control_document("On Beat 14.")
        self.client.force_authenticate(self.reviewer)

        self.assertEqual(self.request_score().status_code, 403)
        self.assertFalse(ModelScore.objects.exists())

    def test_the_list_takes_the_same_queries_for_any_number_of_models(self):
        self.control_document("On Beat 14.")
        # Models, their scores, the control set and the custom recognizers.
        for name in ("model-b", "model-c"):
            with self.assertNumQueries(4):
                self.client.get(LIST_URL)
            self.scored()
            self.make_model(name)


class ScoreAllTests(ScoringTestCase):
    def score_all(self):
        return self.client.post(reverse("score-all-models"))

    def test_only_models_without_an_up_to_date_score_are_scored(self):
        self.control_document("On Beat 14.", ["Beat 14"])
        out_of_date, failed, never, live, current = (
            self.make_model(name)
            for name in ("out-of-date", "failed", "never", "live", "current")
        )
        self.request_score(out_of_date)
        self.control_document("Another one.")
        for model in (self.model, current):
            self.request_score(model)
        ModelScore.objects.create(model=failed, status="failed")
        ModelScore.objects.create(model=live, status="running")
        self.load.reset_mock()

        response = self.score_all()

        self.assertEqual(response.status_code, status.HTTP_202_ACCEPTED)
        self.assertEqual(response.data, {"queued": 3})
        self.assertCountEqual(
            [call.args[0] for call in self.load.call_args_list],
            [out_of_date.path, failed.path, never.path],
        )
        self.assertFalse(self.control_score(failed)["figures"]["out_of_date"])
        self.assertEqual(self.score_all().data, {"queued": 0})

    def test_models_are_scored_one_at_a_time_the_active_one_first(self):
        self.control_document("On Beat 14.")
        active = self.make_model("active", is_active=True)
        self.make_model("newest")
        self.queue.side_effect = None

        self.score_all()

        # One task, which queues the next when it's done.
        order = []
        while self.queue.called:
            self.queue.assert_called_once()
            _, *score_ids = self.queue.call_args.args
            order.append(ModelScore.objects.get(pk=score_ids[0]).model.name)
            self.queue.reset_mock()
            score_model(*score_ids)
        self.assertEqual(order, [active.name, "newest", "model-a"])

    def test_one_failing_does_not_stop_the_rest(self):
        self.control_document("On Beat 14.")
        broken = self.make_model("broken", is_active=True)
        shutil.rmtree(broken.path)

        self.score_all()

        self.assertEqual(self.control_score(broken)["status"], "failed")
        self.assertEqual(self.control_score()["status"], "succeeded")

    def test_the_rest_carry_on_when_a_killed_worker_s_task_comes_back(self):
        self.control_document("On Beat 14.")
        killed, waiting = (
            ModelScore.objects.create(model=self.model, status=state)
            for state in ("running", "queued")
        )

        score_model(str(killed.pk), str(waiting.pk))

        waiting.refresh_from_db()
        self.assertEqual(waiting.status, "succeeded")

    def test_refused_like_a_single_score(self):
        self.assertEqual(self.score_all().status_code, 400)

        self.control_document("On Beat 14.")
        TrainingControl.get()
        TrainingControl.objects.update(heartbeat_at=timezone.now())
        self.assertEqual(self.score_all().status_code, 409)

        self.client.force_authenticate(self.reviewer)
        self.assertEqual(self.score_all().status_code, 403)
        self.assertFalse(ModelScore.objects.exists())


class FiguresByDocumentTests(ScoringTestCase):
    def by_document(self):
        return self.client.get(reverse("model-score", args=[self.model.pk]))

    def named(self, name, *args):
        document = self.control_document(*args)
        document.name = name
        document.save()
        return document

    def test_each_document_is_listed_the_most_missed_first(self):
        self.named("found", "On Beat 14.", ["Beat 14"])
        self.named("nothing to find", "Nothing to withhold.")
        missed = self.named("missed", "Log MP-88 closed.", ["MP-88"])
        self.named("partly", f"{PASSAGE}. MP-90.", [PASSAGE, "MP-90"])
        self.scored("Beat 14", PASSAGE, "Nothing")
        # Still listed by the name it had.
        missed.delete()

        response = self.by_document()

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        listed = response.data["documents"]
        self.assertEqual(
            [document["name"] for document in listed],
            ["missed", "partly", "found", "nothing to find"],
        )
        self.assertFigures(listed[0], missed=1, highlights=(1, 1), wrong=None)
        self.assertEqual(listed[1]["highlights_missed"], 1)
        self.assertFigures(listed[2], missed=0, highlights=(0, 1), wrong=0)
        self.assertFigures(listed[3], missed=None, highlights=(0, 0), wrong=1)
        self.assertTrue(response.data["out_of_date"])
        self.assertIsNotNone(response.data["scored_at"])
        for text in ("MP-88", "Beat 14", "withhold"):
            self.assertNotIn(text, response.content.decode())

    def test_an_earlier_score_is_shown_when_the_latest_failed(self):
        self.control_document("On Beat 14.", ["Beat 14"])
        self.scored("Beat 14")
        shutil.rmtree(self.model.path)
        self.request_score()

        response = self.by_document()

        self.assertFalse(response.data["out_of_date"])
        self.assertEqual(response.data["documents"][0]["missed"], 0)

    def test_a_model_that_has_not_been_scored(self):
        self.assertEqual(
            self.by_document().status_code, status.HTTP_404_NOT_FOUND
        )

    def test_administrators_only(self):
        self.control_document("On Beat 14.")
        self.scored()
        self.client.force_authenticate(self.reviewer)

        self.assertEqual(self.by_document().status_code, 403)
