"""Kafka/Redpanda implementation of EventEvidenceProvider for async order events."""

from __future__ import annotations

import json
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from healtriage.agents.event_plugin import EventEvidence, EventEvidenceStatus


class KafkaOrderEvent(BaseModel):
    """Schema of a serialized ``order.confirmed`` Kafka event payload."""

    correlation_id: str = Field(..., min_length=1)
    order_id: str = ""
    status: str = "confirmed"
    actual_delay_ms: int | None = Field(default=None, ge=0)
    detail: str = ""


class KafkaMessageEnvelope(BaseModel):
    """Kafka consumer record envelope used for both live polling and replay logs."""

    topic: str = "order.confirmed"
    partition: int = Field(default=0, ge=0)
    offset: int = Field(default=0, ge=0)
    key: str | None = None
    value: str
    expected_within_ms: int = Field(default=5000, ge=0)
    observed_delay_ms: int | None = Field(default=None, ge=0)


def parse_kafka_message(
    raw_value: bytes | str,
    *,
    topic: str = "order.confirmed",
    fallback_correlation_id: str | None = None,
    expected_within_ms: int = 5000,
    observed_delay_ms: int | None = None,
    is_simulated: bool = False,
    source: str = "kafka_broker",
) -> EventEvidence | None:
    """Parse raw Kafka message bytes into a typed ``EventEvidence`` record."""
    text = (
        raw_value.decode("utf-8", errors="replace") if isinstance(raw_value, bytes) else raw_value
    )
    try:
        data: Any = json.loads(text)
    except ValueError as exc:
        if fallback_correlation_id is None:
            return None
        return EventEvidence(
            topic=topic,
            correlation_id=fallback_correlation_id,
            status=EventEvidenceStatus.ERROR,
            expected_within_ms=expected_within_ms,
            actual_delay_ms=observed_delay_ms,
            detail=f"Malformed JSON payload on {topic}: {exc}",
            is_simulated=is_simulated,
            source=source,
        )

    if not isinstance(data, dict):
        if fallback_correlation_id is None:
            return None
        return EventEvidence(
            topic=topic,
            correlation_id=fallback_correlation_id,
            status=EventEvidenceStatus.ERROR,
            expected_within_ms=expected_within_ms,
            actual_delay_ms=observed_delay_ms,
            detail=f"Non-object JSON payload on {topic}",
            is_simulated=is_simulated,
            source=source,
        )

    corr_id = str(data.get("correlation_id") or fallback_correlation_id or "").strip()
    if not corr_id:
        return None

    raw_status = str(data.get("status", "confirmed")).strip().lower()
    delay = (
        int(data["actual_delay_ms"])
        if data.get("actual_delay_ms") is not None
        else observed_delay_ms
    )
    detail = str(data.get("detail") or f"status={raw_status} on {topic}")

    if raw_status in {"error", "failed", "dead_letter", "dlq", "malformed"} or (
        "order_id" in raw_status and "error" in detail.lower()
    ):
        ev_status = EventEvidenceStatus.ERROR
    elif raw_status == "late" or (delay is not None and delay > expected_within_ms):
        ev_status = EventEvidenceStatus.LATE
    elif raw_status in {"confirmed", "received", "ok"}:
        ev_status = EventEvidenceStatus.RECEIVED
    else:
        ev_status = EventEvidenceStatus.ERROR
        detail = f"Unrecognized event status {raw_status!r}: {detail}"

    return EventEvidence(
        topic=topic,
        correlation_id=corr_id,
        status=ev_status,
        expected_within_ms=expected_within_ms,
        actual_delay_ms=delay,
        detail=detail,
        is_simulated=is_simulated,
        source=source,
    )


class KafkaEventEvidenceProvider:
    """``EventEvidenceProvider`` backed by Redpanda/Kafka or Kafka-envelope replay logs."""

    def __init__(
        self,
        *,
        bootstrap_servers: str | None = None,
        group_id: str = "healtriage-triage-consumer",
        poll_timeout_s: float = 2.0,
        expected_within_ms: int = 5000,
        envelopes: Sequence[KafkaMessageEnvelope] | None = None,
        replay_log_path: Path | None = None,
        emit_missing_when_absent: bool = True,
    ) -> None:
        self._bootstrap_servers = bootstrap_servers
        self._group_id = group_id
        self._poll_timeout_s = poll_timeout_s
        self._expected_within_ms = expected_within_ms
        self._emit_missing = emit_missing_when_absent
        self._envelopes: list[KafkaMessageEnvelope] = list(envelopes or [])

        if replay_log_path is not None:
            path = Path(replay_log_path)
            if not path.is_file():
                raise FileNotFoundError(f"Kafka envelope replay log not found: {path}")
            raw = json.loads(path.read_text(encoding="utf-8"))
            items = raw.get("records", []) if isinstance(raw, dict) else raw
            self._envelopes.extend(KafkaMessageEnvelope.model_validate(item) for item in items)

    @property
    def provider_name(self) -> str:
        return "kafka" if self._bootstrap_servers else "kafka_replay"

    @property
    def is_simulated(self) -> bool:
        return self._bootstrap_servers is None

    def _lookup_from_envelopes(self, correlation_id: str, topic: str) -> list[EventEvidence]:
        matches: list[EventEvidence] = []
        for env in self._envelopes:
            if env.topic != topic:
                continue
            ev = parse_kafka_message(
                env.value,
                topic=env.topic,
                fallback_correlation_id=env.key,
                expected_within_ms=env.expected_within_ms,
                observed_delay_ms=env.observed_delay_ms,
                is_simulated=True,
                source="kafka_replay_log",
            )
            if ev is not None and ev.correlation_id == correlation_id:
                matches.append(ev)

        if not matches and self._emit_missing:
            return [
                EventEvidence(
                    topic=topic,
                    correlation_id=correlation_id,
                    status=EventEvidenceStatus.MISSING,
                    expected_within_ms=self._expected_within_ms,
                    actual_delay_ms=None,
                    detail=(
                        f"No message observed on Kafka topic '{topic}' for "
                        f"correlation_id='{correlation_id}' within {self._expected_within_ms}ms."
                    ),
                    is_simulated=True,
                    source="kafka_replay_log",
                )
            ]
        return matches

    def _lookup_from_broker(self, correlation_id: str, topic: str) -> list[EventEvidence]:
        from confluent_kafka import Consumer

        consumer = Consumer(
            {
                "bootstrap.servers": self._bootstrap_servers,
                "group.id": self._group_id,
                "auto.offset.reset": "earliest",
            }
        )
        matches: list[EventEvidence] = []
        try:
            consumer.subscribe([topic])
            deadline = time.monotonic() + self._poll_timeout_s
            while time.monotonic() < deadline:
                msg = consumer.poll(timeout=0.25)
                if msg is None:
                    continue
                if msg.error():
                    continue
                key_raw = msg.key()
                key_str = (
                    key_raw.decode("utf-8", errors="replace")
                    if isinstance(key_raw, bytes)
                    else key_raw
                )
                ev = parse_kafka_message(
                    msg.value() or b"",
                    topic=topic,
                    fallback_correlation_id=key_str,
                    expected_within_ms=self._expected_within_ms,
                    is_simulated=False,
                    source="kafka_broker",
                )
                if ev is not None and ev.correlation_id == correlation_id:
                    matches.append(ev)
                    break
        finally:
            consumer.close()

        if not matches and self._emit_missing:
            return [
                EventEvidence(
                    topic=topic,
                    correlation_id=correlation_id,
                    status=EventEvidenceStatus.MISSING,
                    expected_within_ms=self._expected_within_ms,
                    actual_delay_ms=None,
                    detail=(
                        f"Broker poll expired after {self._poll_timeout_s}s: no '{topic}' event "
                        f"received for correlation_id='{correlation_id}'."
                    ),
                    is_simulated=False,
                    source="kafka_broker",
                )
            ]
        return matches

    def lookup(
        self,
        correlation_id: str,
        *,
        topic: str = "order.confirmed",
    ) -> list[EventEvidence]:
        """Look up ``order.confirmed`` evidence from Kafka broker or envelope log."""
        if self._bootstrap_servers:
            return self._lookup_from_broker(correlation_id, topic)
        return self._lookup_from_envelopes(correlation_id, topic)
