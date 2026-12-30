import re

from rest_framework import serializers

from .models import (
    DEFAULT_SYSTEM_PROMPT,
    CustomDenyListItem,
    CustomPattern,
    CustomRecognizer,
    LLMPromptSettings,
    Model,
)

# Admin-supplied recognizer patterns run against every uploaded document with no
# match-time timeout, so a catastrophic-backtracking regex would hang the worker.
# We cap the pattern length and probe compiled patterns against adversarial inputs
# under a wall-clock timeout to reject likely-ReDoS patterns at creation time.
_MAX_REGEX_LENGTH = 1000
_REDOS_PROBE_TIMEOUT = 0.25  # seconds
_REDOS_PROBES = [
    "a" * 4096 + "!",
    "0" * 4096 + "!",
    " " * 4096 + "!",
    "a0 " * 1365 + "!",
]


def _is_catastrophic_regex(value):
    """Return True if ``value`` exhibits catastrophic backtracking on a probe.

    Uses the third-party ``regex`` module's match-time ``timeout``. If that module
    is unavailable the check is skipped (syntactic validation still applies)."""
    try:
        import regex
    except ImportError:  # pragma: no cover - regex is a transitive dependency
        return False

    try:
        compiled = regex.compile(value)
    except regex.error:
        # Syntactic errors are reported by the caller's re.compile check.
        return False

    for probe in _REDOS_PROBES:
        try:
            compiled.search(probe, timeout=_REDOS_PROBE_TIMEOUT)
        except TimeoutError:
            return True
    return False


class CustomPatternSerializer(serializers.ModelSerializer):
    class Meta:
        model = CustomPattern
        fields = ["id", "name", "regex", "score"]
        read_only_fields = ["id"]

    def validate_regex(self, value):
        if len(value) > _MAX_REGEX_LENGTH:
            raise serializers.ValidationError(
                f"Pattern is too long (max {_MAX_REGEX_LENGTH} characters)."
            )
        try:
            re.compile(value)
        except re.error as exc:
            raise serializers.ValidationError(f"Invalid regex: {exc}") from exc
        if _is_catastrophic_regex(value):
            raise serializers.ValidationError(
                "Pattern is too slow (possible catastrophic backtracking). "
                "Simplify nested quantifiers such as (a+)+ or (a|a)*."
            )
        return value


class CustomDenyListItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = CustomDenyListItem
        fields = ["id", "value"]
        read_only_fields = ["id"]


class CustomRecognizerSerializer(serializers.ModelSerializer):
    patterns = CustomPatternSerializer(many=True, required=False, default=list)
    deny_list = CustomDenyListItemSerializer(
        many=True, required=False, default=list
    )

    class Meta:
        model = CustomRecognizer
        fields = [
            "id",
            "name",
            "description",
            "entity_type",
            "is_active",
            "created_at",
            "updated_at",
            "patterns",
            "deny_list",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]

    def validate(self, data):
        # Only enforce the constraint when at least one of the list fields is
        # being explicitly set (i.e. not a partial update on unrelated fields).
        if "patterns" in data or "deny_list" in data:
            patterns = data.get("patterns", [])
            deny_list = data.get("deny_list", [])
            if not patterns and not deny_list:
                raise serializers.ValidationError(
                    "A recognizer must have at least one pattern or deny-list item."
                )
        return data

    def create(self, validated_data):
        patterns_data = validated_data.pop("patterns", [])
        deny_list_data = validated_data.pop("deny_list", [])
        recognizer = CustomRecognizer.objects.create(**validated_data)
        for p in patterns_data:
            CustomPattern.objects.create(recognizer=recognizer, **p)
        for d in deny_list_data:
            CustomDenyListItem.objects.create(recognizer=recognizer, **d)
        return recognizer

    def update(self, instance, validated_data):
        patterns_data = validated_data.pop("patterns", None)
        deny_list_data = validated_data.pop("deny_list", None)
        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        instance.save()
        if patterns_data is not None:
            instance.patterns.all().delete()
            for p in patterns_data:
                CustomPattern.objects.create(recognizer=instance, **p)
        if deny_list_data is not None:
            instance.deny_list.all().delete()
            for d in deny_list_data:
                CustomDenyListItem.objects.create(recognizer=instance, **d)
        return instance


class LLMPromptSettingsSerializer(serializers.ModelSerializer):
    default_system_prompt = serializers.SerializerMethodField()

    class Meta:
        model = LLMPromptSettings
        fields = ["system_prompt", "default_system_prompt"]
        read_only_fields = ["default_system_prompt"]

    def get_default_system_prompt(self, obj):
        return DEFAULT_SYSTEM_PROMPT


class ModelSerializer(serializers.ModelSerializer):
    class Meta:
        model = Model
        fields = [
            "id",
            "name",
            "path",
            "is_active",
            "created_at",
            "precision",
            "recall",
            "f1_score",
        ]
        # A model is made active through /models/<id>/set-active, which compares
        # it with the active one first.
        read_only_fields = [
            "path",
            "is_active",
            "created_at",
            "precision",
            "recall",
            "f1_score",
        ]
