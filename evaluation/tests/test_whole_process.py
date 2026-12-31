import io
import json
from datetime import date, timedelta
from unittest.mock import MagicMock, patch

from auditlog.models import LogEntry
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from docx import Document as DocxDocument
from docx.enum.text import WD_COLOR_INDEX

from cases.models import Case, Document, Redaction
from cases.services import process_document_and_create_redactions
from detection.extractors.presidio_provider import recognizers_fingerprint
from detection.loader import GLiNERModelManager, SpanCatModelManager
from detection.models import CustomPattern, CustomRecognizer
from evaluation.models import ControlDocument, ModelScore
from evaluation.whole_process import suggest

from .test_control_documents import highlighted_docx
from .test_scoring import ScoringTestCase

OPERATIONAL = WD_COLOR_INDEX.TURQUOISE
THIRD_PARTY = WD_COLOR_INDEX.BRIGHT_GREEN


class WholeProcessTestCase(ScoringTestCase):
    """
    Scores a model with every other detector in place of the real one.

    ``self.marks`` is what SpanCat marks, on its own and in the whole process,
    and ``self.people`` and ``self.details`` what GLiNER finds.
    """

    def setUp(self):
        super().setUp()
        self.people, self.details = [], []
        for manager in (GLiNERModelManager, SpanCatModelManager):
            manager.unload_cached()
            self.addCleanup(manager.unload_cached)
        self.patch("detection.loader._load_gliner_model")
        # What the managers would load: the active model.
        self.load_active = self.patch(
            "detection.loader.load_spancat_model",
            side_effect=lambda path: path,
        )
        self.spancat = self.patch(
            "detection.extractors.spancat_extractor.extract_with_spancat",
            side_effect=self.found_by_spancat,
        )
        self.gliner = self.patch(
            "detection.extractors.gliner_extractor.extract_with_gliner",
            side_effect=self.found_by_gliner,
        )
        # The real one's fingerprint, but it finds nothing.
        nothing = MagicMock()
        type(nothing).fingerprint = property(
            lambda _: recognizers_fingerprint()
        )
        nothing.extract_custom.return_value = []
        nothing.extract_third_party.return_value = []
        nothing.extract_operational.return_value = []
        self.patch(
            "detection.extractors.presidio_provider.PresidioEngineProvider"
            ".acquire_snapshot",
            return_value=nothing,
        )

    def found_by_spancat(self, nlp, text):
        return [
            {
                **span,
                "text": text[span["start_char"] : span["end_char"]],
                "entity_type": None,
            }
            for span in self.extract(nlp, text)
        ]

    def found_by_gliner(self, model, text):
        return [
            {
                "text": phrase,
                "label": "THIRD_PARTY",
                "start_char": text.index(phrase),
                "end_char": text.index(phrase) + len(phrase),
                "entity_type": entity_type,
            }
            for entity_type, phrases in (
                ("person name", self.people),
                ("address", self.details),
            )
            for phrase in phrases
            if phrase in text
        ]

    def add(self, *runs, name="log.docx", subject="Nadia Farrow", dob=None):
        """A control document whose one paragraph is *runs*."""
        runs = [run if isinstance(run, tuple) else (run, None) for run in runs]
        self.assertEqual(
            self.upload(highlighted_docx(*runs), name).status_code, 201
        )
        document = ControlDocument.objects.get(name=name)
        document.data_subject_name = subject
        document.data_subject_dob = dob
        document.save()
        return document

    def shown(self):
        return self.client.get(
            reverse("model-score", args=[self.model.pk])
        ).data

    def whole_process(self, *operational, people=(), details=()):
        """The whole process's figures once the detectors find these."""
        self.people, self.details = people, details
        self.scored(*operational)
        found = self.shown()["whole_process"]
        self.assertEqual(found["error"], "")
        return found["figures"]


class WholeProcessFiguresTests(WholeProcessTestCase):
    def test_each_kind_of_highlight_has_its_own_figures(self):
        # 6 letters and digits, then 10.
        self.add(
            ("Beat 14", OPERATIONAL), " saw ", ("Kyle Bexley", THIRD_PARTY)
        )

        found = self.whole_process("Beat 14")
        self.assertFigures(
            found["operational"], missed=0, highlights=(0, 1), wrong=0
        )
        self.assertFigures(
            found["third_party"], missed=1, highlights=(1, 1), wrong=None
        )

        found = self.whole_process(people=["Kyle"], details=["saw"])
        self.assertFigures(
            found["operational"], missed=1, highlights=(1, 1), wrong=None
        )
        self.assertFigures(
            found["third_party"], missed=6 / 10, highlights=(0, 1), wrong=3 / 7
        )

    def test_the_wrong_type_counts_as_found(self):
        self.add(
            ("Beat 14", OPERATIONAL), " saw ", ("Kyle Bexley", THIRD_PARTY)
        )

        found = self.whole_process("Kyle Bexley", details=["Beat 14"])

        for kind in ("operational", "third_party"):
            self.assertFigures(
                found[kind], missed=0, highlights=(0, 1), wrong=0
            )

    def test_the_data_subjects_own_details_are_not_suggested(self):
        self.add("Nadia Farrow, 9 Orchard Bank")

        found = self.whole_process(
            people=["Nadia Farrow"], details=["9 Orchard Bank"]
        )

        for kind in ("operational", "third_party"):
            self.assertFigures(
                found[kind], missed=None, highlights=(0, 0), wrong=None
            )

    def test_a_third_partys_detail_taken_for_the_data_subjects_is_missed(self):
        # Beside the data subject's name, so put down as theirs.
        self.add("Nadia Farrow, ", ("9 Orchard Bank", THIRD_PARTY))

        found = self.whole_process(
            people=["Nadia Farrow"], details=["9 Orchard Bank"]
        )

        self.assertFigures(
            found["third_party"], missed=1, highlights=(1, 1), wrong=None
        )

    def test_the_data_subjects_name_inside_a_wider_suggestion(self):
        # 5 letters and digits highlighted either side of the name's 11.
        self.add(("Told ", OPERATIONAL), "Nadia Farrow", (" X", OPERATIONAL))

        found = self.whole_process("Told Nadia Farrow X")

        self.assertFigures(
            found["operational"], missed=0, highlights=(0, 2), wrong=0
        )

    def test_documents_without_a_data_subject_are_left_out(self):
        self.add(("Beat 14", OPERATIONAL))
        self.add(("MP-88", OPERATIONAL), name="nobody.docx", subject="")

        self.scored("Beat 14")

        shown = self.shown()
        self.assertEqual(shown["highlights"], 2)
        self.assertEqual(shown["whole_process"]["left_out"], 1)
        self.assertFigures(
            shown["whole_process"]["figures"]["operational"],
            missed=0,
            highlights=(0, 1),
            wrong=0,
        )

    def test_with_no_data_subjects_at_all_there_are_no_figures(self):
        self.add(("Beat 14", OPERATIONAL), subject="")

        self.assertIsNone(self.whole_process("Beat 14"))
        self.assertEqual(self.shown()["whole_process"]["left_out"], 1)


class WholeProcessByDocumentTests(WholeProcessTestCase):
    def test_each_document_is_listed_the_most_missed_first(self):
        self.add(("Beat 14", OPERATIONAL), name="found.docx")
        # 5 of 11 letters and digits missed, then 10 of 14.
        self.add(
            ("Beat 15", OPERATIONAL),
            " and ",
            ("KZ-771", OPERATIONAL),
            name="some.docx",
        )
        self.add(
            ("MP-88", OPERATIONAL),
            " and ",
            ("Kyle Bexley", THIRD_PARTY),
            name="most.docx",
        )
        self.add("Nothing here", name="a-nothing.docx")
        self.add(("MP-99", OPERATIONAL), name="nobody.docx", subject="")
        self.scored("Beat 14", "Beat 15", "MP-88", "Nothing")

        response = self.client.get(
            reverse("model-score", args=[self.model.pk])
        )

        listed = response.data["whole_process"]["documents"]
        self.assertEqual(
            [document["name"] for document in listed],
            [
                "most.docx",
                "some.docx",
                "a-nothing.docx",
                "found.docx",
                "nobody.docx",
            ],
        )
        most = listed[0]["figures"]
        self.assertFigures(
            most["operational"], missed=0, highlights=(0, 1), wrong=0
        )
        self.assertFigures(
            most["third_party"], missed=1, highlights=(1, 1), wrong=None
        )
        self.assertFigures(
            listed[2]["figures"]["operational"],
            missed=None,
            highlights=(0, 0),
            wrong=1,
        )
        self.assertIsNone(listed[-1]["figures"])
        for text in ("Beat", "MP-", "Bexley", "Farrow"):
            self.assertNotIn(text, response.content.decode())


class WholeProcessRunTests(WholeProcessTestCase):
    @staticmethod
    def report():
        """A Word file where the data subject comes up in different ways."""
        doc = DocxDocument()
        for text in (
            "Nadia Farrow, 9 Orchard Bank. Born 22/05/1979.",
            "Officer 4417 told Nadia Farrow that Kyle Bexley was on Beat 14.",
        ):
            doc.add_paragraph(text)
        buffer = io.BytesIO()
        doc.save(buffer)
        return buffer.getvalue()

    def test_a_case_document_gets_the_same_suggestions(self):
        dob = date(1979, 5, 22)
        self.upload(self.report())
        control = ControlDocument.objects.get()
        control.data_subject_name = "Nadia Farrow"
        control.data_subject_dob = dob
        control.save()
        self.marks = {
            "OPERATIONAL": ["Officer 4417 told Nadia Farrow that", "Beat 14"]
        }
        self.model.is_active = True
        self.model.save()
        text = control.extracted_text
        self.people = ["Nadia Farrow", "Kyle Bexley"]
        self.details = ["9 Orchard Bank", "22/05/1979"]

        with patch("cases.models.async_task", return_value="task"):
            case = Case.objects.create(
                case_reference="C1",
                data_subject_name="Nadia Farrow",
                data_subject_dob=dob,
            )
            document = Document.objects.create(
                case=case,
                original_file=SimpleUploadedFile("log.docx", self.report()),
                status=Document.Status.PROCESSING,
            )
            process_document_and_create_redactions(document.pk)

        suggested, disclosed = suggest(control, self.model.path, None)

        types = Redaction.RedactionType
        labels = {
            types.OPERATIONAL_DATA: "OPERATIONAL",
            types.THIRD_PARTY_PII: "THIRD_PARTY",
            types.DS_INFORMATION: "DISCLOSED",
        }
        self.assertCountEqual(
            [
                (text[r.start_char : r.end_char], labels[r.redaction_type])
                for r in document.redactions.all()
            ],
            [
                *((text[start:end], label) for start, end, label in suggested),
                *((text[start:end], "DISCLOSED") for start, end in disclosed),
            ],
        )
        # Its first mention, the address beside it, the one inside the
        # officer's passage, and the date of birth.
        self.assertEqual(len(disclosed), 4)

    def test_the_model_being_scored_is_used_not_the_active_one(self):
        self.make_model("active", is_active=True)
        self.add(("Beat 14", OPERATIONAL))

        self.whole_process("Beat 14")

        self.assertEqual(
            [call.args[0] for call in self.spancat.call_args_list],
            [self.model.path],
        )
        self.load_active.assert_not_called()

    @override_settings(OLLAMA_ENABLED=True)
    def test_the_contextual_ai_is_never_called(self):
        self.add(("Beat 14", OPERATIONAL))

        with patch(
            "detection.extractors.gemma_extractor.extract_with_gemma"
        ) as gemma:
            self.whole_process("Beat 14")

        gemma.assert_not_called()

    def test_a_failure_keeps_the_trained_models_figures(self):
        self.add(("Beat 14", OPERATIONAL))
        self.gliner.side_effect = ValueError("bad text: Beat 14")

        with self.assertLogs("evaluation", "ERROR") as logs:
            found = self.scored("Beat 14")

        self.assertEqual(found["missed"], 0)
        shown = self.shown()["whole_process"]
        self.assertIsNone(shown["figures"])
        self.assertIn("ValueError", shown["error"])
        self.assertNotIn("Beat 14", json.dumps([shown, logs.output]))
        self.recycle.assert_called_once_with()

    def test_a_document_that_no_longer_reads_the_same(self):
        document = self.add(("Beat 14", OPERATIONAL))
        document.extracted_text = "Beat 14 "
        document.save()

        self.scored("Beat 14")

        shown = self.shown()["whole_process"]
        self.assertIsNone(shown["figures"])
        self.assertIn("The text of log.docx", shown["error"])

    def test_a_worker_killed_part_way_keeps_the_trained_models_figures(self):
        self.add(("Beat 14", OPERATIONAL))
        during = []

        def look(*args):
            during.append((self.control_score(), self.shown()))
            return [], []

        self.patch("evaluation.tasks.suggest", side_effect=look)
        self.scored("Beat 14")

        [(listed, shown)] = during
        self.assertEqual(listed["status"], "running")
        self.assertEqual(listed["figures"]["missed"], 0)
        self.assertIsNotNone(shown["scored_at"])
        self.assertEqual(
            shown["whole_process"],
            {
                "figures": None,
                "error": "",
                "documents": [],
                "out_of_date": False,
                "left_out": 0,
            },
        )

        ModelScore.objects.update(
            status="running",
            started_at=timezone.now() - timedelta(days=2),
            whole_process_documents=[],
        )
        self.assertEqual(self.control_score()["figures"]["missed"], 0)
        self.assertEqual(
            self.shown()["whole_process"]["error"], ModelScore.NEVER_FINISHED
        )

    def test_activating_a_model_ignores_the_whole_process(self):
        self.add(("Beat 14", OPERATIONAL), " saw Kyle Bexley")
        self.whole_process("Beat 14")
        self.model.is_active = True
        self.model.save()
        self.model = self.make_model("worse-as-a-whole")
        self.whole_process("Beat 14", people=["Kyle Bexley"])

        response = self.client.post(
            reverse("model-set-active", args=[self.model.pk])
        )

        self.assertEqual(response.status_code, 200)

    def test_nothing_recorded_or_logged_holds_what_is_in_the_document(self):
        self.add(
            ("Beat 14", OPERATIONAL),
            " told Nadia Farrow",
            dob=date(1979, 5, 22),
        )

        logged = []
        # Every logger's own records: some don't pass them to the root logger.
        with patch(
            "logging.Logger.handle",
            side_effect=lambda record: logged.append(record.getMessage()),
        ):
            self.whole_process("Beat 14", people=["Nadia Farrow"])

        recorded = json.dumps(
            [
                self.shown(),
                list(ModelScore.objects.values()),
                list(LogEntry.objects.values()),
                logged,
            ],
            default=str,
        )
        for private in ("Beat 14", "Farrow", "1979"):
            self.assertNotIn(private, recorded)


class OutOfDateTests(WholeProcessTestCase):
    def setUp(self):
        super().setUp()
        self.document = self.add(("Beat 14", OPERATIONAL))
        self.recognizer = CustomRecognizer.objects.create(
            name="Beats", entity_type="OPERATIONAL"
        )
        CustomPattern.objects.create(
            recognizer=self.recognizer, regex="Beat [0-9]+", score=0.9
        )
        self.whole_process("Beat 14")

    def assertOutOfDate(self, *, trained, whole):
        listed, shown = self.control_score(), self.shown()
        for figures in (listed["figures"], shown):
            self.assertEqual(figures["out_of_date"], trained)
        self.assertEqual(
            listed["whole_process"], "out_of_date" if whole else "current"
        )
        self.assertEqual(shown["whole_process"]["out_of_date"], whole)

    def score_all(self):
        return self.client.post(reverse("score-all-models")).data["queued"]

    def set_pattern(self, regex):
        # Not save(), which a bulk edit wouldn't call.
        self.recognizer.patterns.update(regex=regex)

    def set_subject(self, name, dob=None):
        self.client.patch(
            reverse("control-document-detail", args=[self.document.pk]),
            {"data_subject_name": name, "data_subject_dob": dob},
            format="json",
        )

    def test_only_the_whole_process_depends_on_these(self):
        self.assertOutOfDate(trained=False, whole=False)
        for description, change, undo in (
            (
                "a recognizer's pattern",
                lambda: self.set_pattern("Beat"),
                lambda: self.set_pattern("Beat [0-9]+"),
            ),
            (
                "a recognizer turned off",
                lambda: CustomRecognizer.objects.update(is_active=False),
                lambda: CustomRecognizer.objects.update(is_active=True),
            ),
            (
                "the data subject's name",
                lambda: self.set_subject("Callum Reeve"),
                lambda: self.set_subject("Nadia Farrow"),
            ),
            (
                "their date of birth",
                lambda: self.set_subject("Nadia Farrow", "1979-05-22"),
                lambda: self.set_subject("Nadia Farrow"),
            ),
        ):
            with self.subTest(description):
                change()
                self.assertOutOfDate(trained=False, whole=True)
                undo()
                self.assertOutOfDate(trained=False, whole=False)

        with override_settings(GLINER_MODEL="another/model"):
            self.assertOutOfDate(trained=False, whole=True)

    def test_changing_the_control_set_puts_both_out_of_date(self):
        added = self.add("Another one.", name="another.docx")
        self.assertOutOfDate(trained=True, whole=True)

        added.delete()
        self.assertOutOfDate(trained=False, whole=False)

    def test_score_all_covers_a_model_when_either_set_needs_it(self):
        self.assertEqual(self.score_all(), 0)

        self.set_pattern("Beat")
        self.assertEqual(self.score_all(), 1)
        self.assertOutOfDate(trained=False, whole=False)

        # As a model scored before the whole process was, or whose failed.
        ModelScore.objects.update(
            whole_process_documents=[], whole_process_fingerprint=""
        )
        self.assertEqual(self.control_score()["whole_process"], "missing")
        self.assertEqual(self.score_all(), 1)
        self.assertEqual(self.control_score()["whole_process"], "current")

    def test_activating_with_an_out_of_date_whole_process(self):
        self.make_model("active", is_active=True)
        self.client.post(reverse("score-all-models"))
        self.set_pattern("Beat")

        response = self.client.post(
            reverse("model-set-active", args=[self.model.pk])
        )

        self.assertEqual(response.status_code, 200)
