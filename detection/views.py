import multiprocessing
import re

from rest_framework import status
from rest_framework.generics import (
    ListCreateAPIView,
    RetrieveUpdateDestroyAPIView,
)
from rest_framework.permissions import IsAdminUser
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import CustomRecognizer, LLMPromptSettings
from .serializers import (
    CustomRecognizerSerializer,
    LLMPromptSettingsSerializer,
)

_MAX_SAMPLE_TEXT_LENGTH = 10_000


def _regex_worker(pattern_str, sample_text, queue):
    compiled = re.compile(pattern_str)
    matches = [
        {"start": m.start(), "end": m.end(), "text": m.group()}
        for m in compiled.finditer(sample_text)
    ]
    queue.put(matches)


class CustomRecognizerListCreateView(ListCreateAPIView):
    """List all custom recognizers or create a new one (admin only)."""

    permission_classes = [IsAdminUser]
    queryset = CustomRecognizer.objects.prefetch_related(
        "patterns", "deny_list"
    )
    serializer_class = CustomRecognizerSerializer


class CustomRecognizerDetailView(RetrieveUpdateDestroyAPIView):
    """Retrieve, update, or delete a custom recognizer (admin only)."""

    permission_classes = [IsAdminUser]
    queryset = CustomRecognizer.objects.prefetch_related(
        "patterns", "deny_list"
    )
    serializer_class = CustomRecognizerSerializer


class ValidateRegexView(APIView):
    """
    Validate a regex pattern against sample text without saving anything
    (admin only).
    """

    permission_classes = [IsAdminUser]

    def post(self, request):
        pattern = request.data.get("pattern", "")
        sample_text = request.data.get("sample_text", "")
        if not pattern:
            return Response(
                {"error": "pattern is required"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if len(sample_text) > _MAX_SAMPLE_TEXT_LENGTH:
            return Response(
                {
                    "valid": False,
                    "error": f"sample_text exceeds {_MAX_SAMPLE_TEXT_LENGTH} character limit",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            re.compile(pattern)
        except re.error as exc:
            return Response(
                {"valid": False, "error": str(exc)},
                status=status.HTTP_400_BAD_REQUEST,
            )

        queue = multiprocessing.Queue()
        p = multiprocessing.Process(
            target=_regex_worker, args=(pattern, sample_text, queue)
        )
        p.start()
        p.join(timeout=5)
        if p.is_alive():
            p.kill()
            p.join()
            return Response(
                {
                    "valid": False,
                    "error": "Regex timed out — pattern is too complex",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        matches = queue.get() if not queue.empty() else []
        return Response({"valid": True, "matches": matches})


class LLMPromptSettingsView(APIView):
    """GET/PATCH the singleton LLM system prompt (admin only)."""

    permission_classes = [IsAdminUser]

    def get(self, request):
        return Response(
            LLMPromptSettingsSerializer(LLMPromptSettings.get()).data
        )

    def patch(self, request):
        serializer = LLMPromptSettingsSerializer(
            LLMPromptSettings.get(), data=request.data, partial=True
        )
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)
