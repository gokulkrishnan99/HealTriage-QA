"""Event-evidence plugin interface for correlating UI failures with async backend events.

Phase 3 ships the clean ``EventEvidenceProvider`` protocol plus a clearly
labeled ``SimulatedEventEvidenceProvider`` backed by JSON fixtures. Phase 5 adds
the real Kafka/Redpanda consumer implementation behind this same interface.
"""

from __future__ import annotations

import json
from enum import StrEnum
from pathlib import Path
from typing import Protocol

from pydantic import BaseModel, Field


class EventEvidenceStatus(StrEnum):
    """Observed status of an expected asynchronous domain event."""

    RECEIVED = "received"
    MISSING = "missing"
    LATE = "late"
    ERROR = "error"


class EventEvidence(BaseModel):
    """Structured event-correlation evidence consumed by FailureTriageAgent."""

    topic: str = Field(..., min_length=1)
    correlation_id: str = Field(..., min_length=1)
    status: EventEvidenceStatus
    expected_within_ms: int = Field(default=5000, ge=0)
    actual_delay_ms: int | None = Field(default=None, ge=0)
    detail: str = ""
    is_simulated: bool = True
    source: str = "simulated_fixture"


class EventEvidenceProvider(Protocol):
    """Plugin interface implemented by simulated fixtures (Phase 3) and Kafka (Phase 5)."""

    @property
    def provider_name(self) -> str:
        """Short identifier for this event-evidence backend."""

    @property
    def is_simulated(self) -> bool:
        """True when backed by static JSON fixtures rather than a live broker."""

    def lookup(
        self,
        correlation_id: str,
        *,
        topic: str = "order.confirmed",
    ) -> list[EventEvidence]:
        """Return observed/missing event evidence records for ``correlation_id``."""


class SimulatedEventEvidenceProvider:
    """Simulated JSON-fixture implementation of ``EventEvidenceProvider`` (Phase 3)."""

    def __init__(self, fixtures_path: Path) -> None:
        if not fixtures_path.is_file():
            raise FileNotFoundError(f"Simulated event fixtures not found: {fixtures_path}")
        raw = json.loads(fixtures_path.read_text(encoding="utf-8"))
        entries = raw.get("events", []) if isinstance(raw, dict) else raw
        self._records: list[EventEvidence] = [
            EventEvidence.model_validate({**item, "is_simulated": True}) for item in entries
        ]

    @property
    def provider_name(self) -> str:
        return "simulated_json"

    @property
    def is_simulated(self) -> bool:
        return True

    def lookup(
        self,
        correlation_id: str,
        *,
        topic: str = "order.confirmed",
    ) -> list[EventEvidence]:
        """Return simulated event evidence records matching ``correlation_id`` and ``topic``."""
        return [
            rec
            for rec in self._records
            if rec.correlation_id == correlation_id and rec.topic == topic
        ]
