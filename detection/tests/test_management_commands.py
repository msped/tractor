import json
import tempfile
from io import StringIO
from pathlib import Path
from unittest.mock import MagicMock, patch

import requests
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, override_settings

from training.tests.base import NetworkBlockerMixin

COMMAND = "detection.management.commands.download_models"


HERON = "docling-project--docling-layout-heron"
TABLES = "docling-project--docling-models"


@override_settings(
    GLINER_MODEL="urchade/gliner_medium-v2.1",
    DOCLING_MODEL="docling-project/docling-layout-heron",
    OLLAMA_HOST="http://ollama:11434",
    OLLAMA_MODEL="gemma4:e4b",
    OLLAMA_ENABLED=True,
)
class DownloadModelsCommandTests(NetworkBlockerMixin, SimpleTestCase):
    """Every download is faked: the fakes write a file where the real one
    would save a model, into a temporary folder in place of nlp_models/."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        base_dir = override_settings(BASE_DIR=folder.name)
        base_dir.enable()
        self.addCleanup(base_dir.disable)
        self.models_dir = Path(folder.name) / "nlp_models"
        self.docling_dir = self.models_dir / "docling"
        self.gliner_dir = self.models_dir / "urchade_gliner_medium_v2_1"
        self._patch(f"{COMMAND}.PDF_LAYOUT_MODELS_PATH", str(self.docling_dir))

        self.gliner = self._patch("gliner.GLiNER")
        self.gliner.from_pretrained.return_value.save_pretrained = (
            self._write_model
        )
        stages = "docling.models.stages"
        self.layout = self._patch(
            f"{stages}.layout.layout_model.LayoutModel.download_models",
            MagicMock(side_effect=self._fake_docling_download),
        )
        self.tables = self._patch(
            f"{stages}.table_structure.table_structure_model"
            ".TableStructureModel.download_models",
            MagicMock(side_effect=self._fake_docling_download),
        )
        self.ollama_get = self._patch(f"{COMMAND}.requests.get")
        self.ollama_get.return_value.json.return_value = {"models": []}
        self.ollama_post = self._patch(f"{COMMAND}.requests.post")
        self._ollama_replies({"status": "success"})

    def _fake_docling_download(self, local_dir, **_):
        self._write_model(local_dir)

    def _patch(self, target, *args):
        patcher = patch(target, *args)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def _write_model(self, folder, content="new"):
        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "weights").write_text(content)

    def _ollama_replies(self, *updates):
        response = self.ollama_post.return_value.__enter__.return_value
        response.iter_lines.return_value = [
            json.dumps(update).encode() for update in updates
        ]

    def _run(self, *args):
        out = StringIO()
        call_command("download_models", *args, stdout=out)
        return out.getvalue()

    def _downloaded(self):
        return sorted(
            str(path.parent.relative_to(self.models_dir))
            for path in self.models_dir.rglob("weights")
        )

    def test_downloads_every_model(self):
        output = self._run()

        self.gliner.from_pretrained.assert_called_once_with(
            "urchade/gliner_medium-v2.1", force_download=False
        )
        spec = self.layout.call_args.kwargs["layout_model_config"]
        self.assertEqual(spec.repo_id, "docling-project/docling-layout-heron")
        self.assertEqual(
            self._downloaded(),
            [
                f"docling/{HERON}",
                f"docling/{TABLES}",
                "urchade_gliner_medium_v2_1",
            ],
        )
        self.assertIn(f"Saved to {self.gliner_dir}", output)
        self.assertIn("Pulled gemma4:e4b", output)
        self.assertNotIn("To use", output)

    def test_the_settings_choose_the_models(self):
        with override_settings(
            GLINER_MODEL="example/gliner",
            DOCLING_MODEL="example/layout",
            OLLAMA_MODEL="example:1b",
        ):
            output = self._run()

        self.assertEqual(
            self._downloaded(),
            [
                "docling/docling-project--docling-models",
                "docling/example--layout",
                "example_gliner",
            ],
        )
        self.assertIn("Pulled example:1b", output)
        self.assertNotIn("To use", output)

    def test_an_option_swaps_one_model_and_says_how_to_use_it(self):
        for option, setting, folder in (
            ("--gliner", "GLINER_MODEL", "example_other"),
            ("--docling", "DOCLING_MODEL", "docling/example--other"),
        ):
            with self.subTest(option):
                output = self._run(f"{option}=example/other")

                self.assertIn(folder, self._downloaded())
                self.assertEqual(output.count("To use"), 1)
                self.assertIn(f"set {setting}=example/other", output)

    def test_ollama_option_swaps_the_model_pulled(self):
        output = self._run("--ollama=gemma3:1b")

        self.assertEqual(
            self.ollama_post.call_args.kwargs["json"], {"model": "gemma3:1b"}
        )
        self.assertIn("set OLLAMA_MODEL=gemma3:1b", output)

    @override_settings(OLLAMA_ENABLED=False)
    def test_ollama_is_left_out_when_off_unless_a_model_is_named(self):
        self.assertIn("Skipped gemma4:e4b: OLLAMA_ENABLED is off", self._run())
        self.ollama_get.assert_not_called()
        self.ollama_post.assert_not_called()

        self._run("--ollama=gemma4:e4b")
        self.ollama_post.assert_called_once()

    def test_no_ollama_downloads_the_rest(self):
        self._run("--no-ollama")

        self.assertEqual(len(self._downloaded()), 3)
        self.ollama_get.assert_not_called()
        self.ollama_post.assert_not_called()

    def test_models_already_downloaded_are_skipped(self):
        self._write_model(self.gliner_dir, "old")
        self._write_model(self.docling_dir / HERON, "old")

        output = self._run()

        self.gliner.from_pretrained.assert_not_called()
        self.layout.assert_not_called()
        self.tables.assert_called_once()
        self.assertIn(
            "Skipped GLiNER model urchade/gliner_medium-v2.1", output
        )

    def test_force_replaces_models_already_downloaded(self):
        folders = (
            self.gliner_dir,
            self.docling_dir / HERON,
            self.docling_dir / TABLES,
        )
        for folder in folders:
            self._write_model(folder, "old")

        self._run("--force")

        self.gliner.from_pretrained.assert_called_once_with(
            "urchade/gliner_medium-v2.1", force_download=True
        )
        self.assertTrue(self.layout.call_args.kwargs["force"])
        self.assertTrue(self.tables.call_args.kwargs["force"])
        for folder in folders:
            self.assertEqual((folder / "weights").read_text(), "new")

    def test_an_interrupted_download_is_not_skipped_next_time(self):
        def interrupted(local_dir, **_):
            self._write_model(local_dir, "half")
            raise ConnectionError("network dropped")

        self.layout.side_effect = interrupted
        with self.assertRaises(ConnectionError):
            self._run()
        self.assertFalse((self.docling_dir / HERON).exists())

        self.layout.side_effect = self._fake_docling_download
        self._run()

        self.assertEqual(
            (self.docling_dir / HERON / "weights").read_text(), "new"
        )

    def test_a_failed_force_keeps_the_old_copy(self):
        self._write_model(self.docling_dir / HERON, "old")
        self.layout.side_effect = ConnectionError("network dropped")

        with self.assertRaises(ConnectionError):
            self._run("--force")

        self.assertEqual(
            (self.docling_dir / HERON / "weights").read_text(), "old"
        )

    def test_gemma_is_pulled_through_ollama(self):
        self._ollama_replies(
            {"status": "pulling manifest"},
            {"status": "pulling 4c27e0f5b5ad", "total": 9_600_000_000},
            {
                "status": "pulling 4c27e0f5b5ad",
                "total": 9_600_000_000,
                "completed": 9_600_000_000,
            },
            {"status": "success"},
        )

        output = self._run()

        args, kwargs = self.ollama_post.call_args
        self.assertEqual(args[0], "http://ollama:11434/api/pull")
        self.assertEqual(kwargs["json"], {"model": "gemma4:e4b"})
        self.assertEqual(output.count("pulling 4c27e0f5b5ad (9,600MB)"), 1)
        self.assertIn("Pulled gemma4:e4b", output)

    def test_gemma_already_in_ollama_is_skipped_unless_forced(self):
        self.ollama_get.return_value.json.return_value = {
            "models": [{"name": "gemma4:e4b"}]
        }

        self.assertIn("Skipped gemma4:e4b", self._run())
        self.ollama_post.assert_not_called()

        self._run("--force")
        self.ollama_post.assert_called_once()

    @override_settings(OLLAMA_MODEL="gemma4")
    def test_a_model_without_a_tag_matches_latest(self):
        self.ollama_get.return_value.json.return_value = {
            "models": [{"name": "gemma4:latest"}]
        }

        self.assertIn("Skipped gemma4", self._run())

    def test_an_error_from_ollama_fails_the_command(self):
        self._ollama_replies(
            {"status": "pulling manifest"},
            {"error": "pull model manifest: file does not exist"},
        )

        with self.assertRaisesMessage(CommandError, "file does not exist"):
            self._run()

    def test_a_pull_that_stops_early_fails_the_command(self):
        self._ollama_replies({"status": "pulling manifest"})

        with self.assertRaisesMessage(CommandError, "before it finished"):
            self._run()

    def test_ollama_not_running_fails_the_command(self):
        self.ollama_get.side_effect = requests.ConnectionError("refused")

        with self.assertRaisesMessage(
            CommandError, "Request to Ollama at http://ollama:11434 failed"
        ):
            self._run()

    @override_settings(OLLAMA_HOST="http://elsewhere.example:11434")
    def test_an_ollama_host_that_is_not_allowed_is_refused(self):
        with self.assertRaisesMessage(CommandError, "not in the allowlist"):
            self._run()

        self.ollama_get.assert_not_called()
