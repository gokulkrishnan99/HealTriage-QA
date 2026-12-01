"""Deterministic validation gates, PII redaction, and untrusted DOM sanitization."""

from sentinel.validation.gate import ActionSpec, LocatorValidationGate
from sentinel.validation.sanitizer import DOMSanitizer, PIIRedactor, SanitizationReport

__all__ = [
    "ActionSpec",
    "DOMSanitizer",
    "LocatorValidationGate",
    "PIIRedactor",
    "SanitizationReport",
]
