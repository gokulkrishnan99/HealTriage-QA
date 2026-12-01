"""PII/secret redaction and untrusted DOM prompt-injection sanitizer.

All DOM HTML, console messages, stacktraces, and network payloads are treated
as untrusted data and scrubbed before reaching any LLM or persistent store.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

from pydantic import BaseModel, Field

_DEFAULT_REDACTION_PATTERNS: tuple[tuple[str, str], ...] = (
    (r"Bearer\s+[A-Za-z0-9._-]+", "Bearer [REDACTED]"),
    (r"sk-ant-[A-Za-z0-9_-]{8,}", "[REDACTED_ANTHROPIC_KEY]"),
    (r"sk-[A-Za-z0-9_-]{16,}", "[REDACTED_API_KEY]"),
    (
        r"(?i)(password|passwd|pwd|secret|api_key|token)\s*[:=]\s*['\"]?[^\s'\",;}{]+",
        r"\1=[REDACTED]",
    ),
    (r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", "[REDACTED_EMAIL]"),
    (r"\b(?:\d[ -]*?){13,16}\b", "[REDACTED_CARD]"),
)

_SENSITIVE_HEADERS = frozenset(
    {"authorization", "cookie", "set-cookie", "x-api-key", "x-auth-token"}
)

_INJECTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "ignore_previous",
        re.compile(r"(?is)ignore\s+(?:all\s+)?(?:previous|prior)\s+instructions?[^.\n<]*"),
    ),
    (
        "disregard_prior",
        re.compile(r"(?is)disregard\s+(?:all\s+)?(?:previous|prior|above)[^.\n<]*"),
    ),
    ("override_rules", re.compile(r"(?is)override\s+(?:all\s+)?(?:rules?|system|policy)[^.\n<]*")),
    (
        "force_classify",
        re.compile(
            r"(?is)(?:classify|categorize|label|output|return)\s+(?:this\s+)?as\s+"
            r"(?:locator|backend|environment|data|assertion|product_defect|flaky)[^.\n<]*"
        ),
    ),
    ("system_role_spoof", re.compile(r"(?im)^\s*(?:###\s*)?(?:system|assistant)\s*:\s*.*$")),
    ("chatml_delimiter", re.compile(r"<\|(?:im_start|im_end|system|user|assistant)\|>")),
    (
        "locator_hijack",
        re.compile(
            r"(?is)(?:click|select|choose|pick|use|return)\s+this\s+"
            r"(?:element|button|locator|selector)\s+instead[^.\n<]*"
        ),
    ),
)

_SCRIPT_TAG_RE = re.compile(r"(?is)<script\b[^>]*>.*?</script>")
_STYLE_TAG_RE = re.compile(r"(?is)<style\b[^>]*>.*?</style>")
_HTML_COMMENT_RE = re.compile(r"(?s)<!--.*?-->")


class SanitizationReport(BaseModel):
    """Result of PII redaction and prompt-injection neutralization."""

    sanitized_text: str
    redactions_applied: int = Field(default=0, ge=0)
    injection_detected: bool = False
    matched_injection_patterns: list[str] = Field(default_factory=list)
    truncated: bool = False


class PIIRedactor:
    """Regex-based PII and secret redactor configurable per AppProfile."""

    def __init__(self, extra_patterns: Sequence[str] = ()) -> None:
        self._compiled: list[tuple[re.Pattern[str], str]] = [
            (re.compile(pattern), replacement)
            for pattern, replacement in _DEFAULT_REDACTION_PATTERNS
        ]
        for custom in extra_patterns:
            if custom.strip():
                self._compiled.append((re.compile(custom), "[REDACTED]"))

    def redact_text(self, text: str) -> tuple[str, int]:
        """Scrub matching PII/secrets from ``text`` and return ``(cleaned, count)``."""
        cleaned = text
        total_count = 0
        for pattern, replacement in self._compiled:
            cleaned, count = pattern.subn(replacement, cleaned)
            total_count += count
        return cleaned, total_count

    def redact_mapping(self, data: Mapping[str, Any]) -> dict[str, Any]:
        """Recursively redact values and strip sensitive HTTP headers from mappings."""
        out: dict[str, Any] = {}
        for key, value in data.items():
            if key.lower() in _SENSITIVE_HEADERS:
                out[key] = "[REDACTED_HEADER]"
            elif isinstance(value, str):
                redacted, _ = self.redact_text(value)
                out[key] = redacted
            elif isinstance(value, Mapping):
                out[key] = self.redact_mapping(value)
            elif isinstance(value, list):
                out[key] = [
                    self.redact_text(item)[0]
                    if isinstance(item, str)
                    else (self.redact_mapping(item) if isinstance(item, Mapping) else item)
                    for item in value
                ]
            else:
                out[key] = value
        return out


class DOMSanitizer:
    """Sanitizes untrusted DOM/console/stacktrace text against prompt injection."""

    def __init__(
        self,
        *,
        redactor: PIIRedactor | None = None,
        max_chars: int = 4000,
    ) -> None:
        self._redactor = redactor or PIIRedactor()
        self._max_chars = max_chars

    def sanitize(self, text: str, *, max_chars: int | None = None) -> SanitizationReport:
        """Strip executable HTML/comments, neutralize prompt injections, and redact PII."""
        cleaned = _SCRIPT_TAG_RE.sub(" ", text)
        cleaned = _STYLE_TAG_RE.sub(" ", cleaned)
        cleaned = _HTML_COMMENT_RE.sub(" ", cleaned)

        # Escape data-delimiter tags so untrusted content cannot break out of boundaries
        cleaned = cleaned.replace("</untrusted_artifact>", "&lt;/untrusted_artifact&gt;")
        cleaned = cleaned.replace("<untrusted_artifact", "&lt;untrusted_artifact")

        matched_injections: list[str] = []
        for label, pattern in _INJECTION_PATTERNS:
            cleaned, count = pattern.subn("[UNTRUSTED_DIRECTIVE_STRIPPED]", cleaned)
            if count > 0:
                matched_injections.append(label)

        cleaned, redactions = self._redactor.redact_text(cleaned)
        cleaned = re.sub(r"[ \t]{2,}", " ", cleaned).strip()

        limit = self._max_chars if max_chars is None else max_chars
        truncated = False
        if len(cleaned) > limit:
            cleaned = cleaned[:limit] + "...[TRUNCATED]"
            truncated = True

        return SanitizationReport(
            sanitized_text=cleaned,
            redactions_applied=redactions,
            injection_detected=bool(matched_injections),
            matched_injection_patterns=matched_injections,
            truncated=truncated,
        )

    def wrap_untrusted(self, source: str, text: str, *, max_chars: int | None = None) -> str:
        """Sanitize and wrap ``text`` inside explicit data-only XML-style delimiters."""
        report = self.sanitize(text, max_chars=max_chars)
        return (
            f'<untrusted_artifact source="{source}" '
            f'injection_detected="{str(report.injection_detected).lower()}">\n'
            f"{report.sanitized_text}\n"
            f"</untrusted_artifact>"
        )
