from auditlog.registry import auditlog
from django.test import TestCase

from training.tests.base import NetworkBlockerMixin

from ..models import (
    DEFAULT_SYSTEM_PROMPT,
    CustomDenyListItem,
    CustomPattern,
    CustomRecognizer,
    LLMPromptSettings,
    Model,
)


class ModelModelTests(NetworkBlockerMixin, TestCase):
    def test_model_str(self):
        model_active = Model.objects.create(
            name="active_model", path="/path/to/active", is_active=True
        )
        self.assertEqual(str(model_active), "active_model (Active)")

        model_inactive = Model.objects.create(
            name="inactive_model", path="/path/to/inactive", is_active=False
        )
        self.assertEqual(str(model_inactive), "inactive_model (Inactive)")

    def test_single_active_model_constraint(self):
        model1 = Model.objects.create(
            name="model1", path="/path/to/model1", is_active=True
        )
        self.assertTrue(model1.is_active)

        model2 = Model.objects.create(
            name="model2", path="/path/to/model2", is_active=True
        )
        self.assertTrue(model2.is_active)

        model1.refresh_from_db()
        self.assertFalse(model1.is_active)

        model2.save()
        self.assertTrue(model2.is_active)
        model1.refresh_from_db()
        self.assertFalse(model1.is_active)

        Model.objects.create(
            name="model3", path="/path/to/model3", is_active=False
        )
        model2.refresh_from_db()
        self.assertTrue(model2.is_active)


class LLMPromptSettingsTests(NetworkBlockerMixin, TestCase):
    def test_default_prompt_asks_for_every_schema_type(self):
        # Gap-fill only uses OP_DATA; a prompt that never asks for it leaves
        # the Gemma stage with nothing to fill (ADR-0005).
        from ..extractors.gemma_extractor import REDACTION_SCHEMA

        types = REDACTION_SCHEMA["properties"]["redactions"]["items"][
            "properties"
        ]["redaction_type"]["enum"]
        for redaction_type in types:
            with self.subTest(redaction_type=redaction_type):
                self.assertIn(f"{redaction_type} -", DEFAULT_SYSTEM_PROMPT)

    def test_get_creates_record_with_default_prompt_when_none_exists(self):
        self.assertEqual(LLMPromptSettings.objects.count(), 0)
        obj = LLMPromptSettings.get()
        self.assertEqual(LLMPromptSettings.objects.count(), 1)
        self.assertEqual(obj.system_prompt, DEFAULT_SYSTEM_PROMPT)

    def test_get_returns_existing_record(self):
        LLMPromptSettings.objects.create(pk=1, system_prompt="custom prompt")
        obj = LLMPromptSettings.get()
        self.assertEqual(LLMPromptSettings.objects.count(), 1)
        self.assertEqual(obj.system_prompt, "custom prompt")

    def test_save_enforces_singleton(self):
        LLMPromptSettings.objects.create(pk=1, system_prompt="first")
        second = LLMPromptSettings(system_prompt="second")
        second.save()
        self.assertEqual(LLMPromptSettings.objects.count(), 1)
        self.assertEqual(
            LLMPromptSettings.objects.get(pk=1).system_prompt, "second"
        )


class AuditRegistrationTests(TestCase):
    def test_recognizer_and_prompt_settings_are_audited(self):
        for model in (
            CustomRecognizer,
            CustomPattern,
            CustomDenyListItem,
            LLMPromptSettings,
        ):
            with self.subTest(model=model.__name__):
                self.assertTrue(auditlog.contains(model))
