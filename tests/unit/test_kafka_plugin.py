"""Unit tests for KafkaEventEvidenceProvider, offline Kafka demo, and Phase 5 Kafka slice."""

from __future__ import annotations

import json
from pathlib import Path

from benchmarks.baselines.triage_baselines import run_kafka_event_triage_slice
from benchmarks.datasets.triage_cases import get_triage_benchmark_cases
from benchmarks.datasets.triage_kafka_cases import (
    get_kafka_replay_envelopes,
    get_kafka_triage_cases,
)

from healtriage.agents import EventEvidenceStatus, KafkaEventEvidenceProvider
from healtriage.agents.kafka_plugin import parse_kafka_message
from healtriage.engine.kafka_demo import main as kafka_demo_main

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_parse_kafka_message_covers_healthy_late_error_and_malformed() -> None:
    ok_ev = parse_kafka_message(
        json.dumps({"correlation_id": "c-1", "status": "confirmed", "actual_delay_ms": 120})
    )
    assert ok_ev is not None and ok_ev.status == EventEvidenceStatus.RECEIVED

    late_ev = parse_kafka_message(
        b'{"correlation_id": "c-2", "status": "confirmed", "actual_delay_ms": 8000}',
        expected_within_ms=5000,
    )
    assert late_ev is not None and late_ev.status == EventEvidenceStatus.LATE

    err_ev = parse_kafka_message(
        json.dumps({"correlation_id": "c-3", "status": "error", "detail": "dlq"})
    )
    assert err_ev is not None and err_ev.status == EventEvidenceStatus.ERROR

    bad_json = parse_kafka_message("{broken", fallback_correlation_id="c-4")
    assert bad_json is not None and bad_json.status == EventEvidenceStatus.ERROR

    non_obj = parse_kafka_message("[1, 2]", fallback_correlation_id="c-5")
    assert non_obj is not None and non_obj.status == EventEvidenceStatus.ERROR


def test_kafka_provider_replay_log_and_missing_events(tmp_path: Path) -> None:
    log_path = tmp_path / "kafka_envelopes.json"
    envelopes = get_kafka_replay_envelopes()
    log_path.write_text(
        json.dumps({"records": [e.model_dump(mode="json") for e in envelopes]}),
        encoding="utf-8",
    )

    provider = KafkaEventEvidenceProvider(replay_log_path=log_path)
    assert provider.provider_name == "kafka_replay"
    assert provider.is_simulated is True

    late = provider.lookup("ord-kfk-late-01")
    assert len(late) == 1 and late[0].status == EventEvidenceStatus.LATE

    malformed = provider.lookup("ord-kfk-err-01")
    assert len(malformed) == 1 and malformed[0].status == EventEvidenceStatus.ERROR

    missing = provider.lookup("ord-kfk-missing-999")
    assert len(missing) == 1 and missing[0].status == EventEvidenceStatus.MISSING

    ok = provider.lookup("ord-kfk-ok-01")
    assert len(ok) == 1 and ok[0].status == EventEvidenceStatus.RECEIVED

    silent = KafkaEventEvidenceProvider(envelopes=[], emit_missing_when_absent=False)
    assert silent.lookup("ord-none") == []


def test_kafka_triage_slice_separate_from_phase3_and_kafka_demo_dry_run() -> None:
    phase3_ids = {c.case_id for c in get_triage_benchmark_cases()}
    kafka_cases = get_kafka_triage_cases()
    assert len(kafka_cases) >= 8
    assert not (phase3_ids & {c.case_id for c in kafka_cases})

    prompts_dir = REPO_ROOT / "prompts"
    rules_summary = run_kafka_event_triage_slice(prompts_dir=prompts_dir, use_mock_llm=False)
    llm_summary = run_kafka_event_triage_slice(prompts_dir=prompts_dir, use_mock_llm=True)

    assert rules_summary.total_cases == 10
    assert (llm_summary.triage_accuracy or 0.0) >= (rules_summary.triage_accuracy or 0.0)
    assert llm_summary.triage_accuracy == 1.0
    assert kafka_demo_main(["--dry-run"]) == 0
