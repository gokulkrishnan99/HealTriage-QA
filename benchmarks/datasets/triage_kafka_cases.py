"""Separate Phase 5 Kafka-plugin triage slice (10 labeled cases, independent of Phase 3).

Tests `KafkaEventEvidenceProvider` across missing, late, malformed/error, and
healthy `order.confirmed` Kafka message envelopes paired with SauceDemo UI runs.
"""

from __future__ import annotations

import json

from benchmarks.datasets.triage_cases import TriageBenchmarkRecord
from healtriage.agents.kafka_plugin import KafkaMessageEnvelope
from healtriage.agents.triage import TriageInput
from healtriage.models import FailureCategory


def get_kafka_replay_envelopes() -> list[KafkaMessageEnvelope]:
    """Deterministic Kafka message envelopes for the 10-case Phase 5 Kafka triage slice."""
    return [
        # Late order.confirmed events (actual delay > 5000ms SLA)
        KafkaMessageEnvelope(
            topic="order.confirmed",
            partition=0,
            offset=10,
            key="ord-kfk-late-01",
            value=json.dumps(
                {
                    "correlation_id": "ord-kfk-late-01",
                    "order_id": "SD-901",
                    "status": "late",
                    "actual_delay_ms": 11800,
                    "detail": "Kafka partition lag delayed order.confirmed 11.8s past 5s SLA",
                }
            ),
            expected_within_ms=5000,
            observed_delay_ms=11800,
        ),
        KafkaMessageEnvelope(
            topic="order.confirmed",
            partition=1,
            offset=11,
            key="ord-kfk-late-02",
            value=json.dumps(
                {
                    "correlation_id": "ord-kfk-late-02",
                    "order_id": "SD-902",
                    "status": "confirmed",
                    "actual_delay_ms": 9450,
                    "detail": "Downstream payment commit arrived after UI timeout",
                }
            ),
            expected_within_ms=5000,
            observed_delay_ms=9450,
        ),
        KafkaMessageEnvelope(
            topic="order.confirmed",
            partition=0,
            offset=12,
            key="ord-kfk-late-03",
            value=json.dumps(
                {
                    "correlation_id": "ord-kfk-late-03",
                    "order_id": "SD-903",
                    "status": "late",
                    "actual_delay_ms": 15200,
                    "detail": "Redpanda consumer rebalance stalled order confirmation",
                }
            ),
            expected_within_ms=5000,
            observed_delay_ms=15200,
        ),
        # Malformed / error order.confirmed payloads
        KafkaMessageEnvelope(
            topic="order.confirmed",
            partition=0,
            offset=13,
            key="ord-kfk-err-01",
            value="{truncated-malformed-json-payload",
            expected_within_ms=5000,
            observed_delay_ms=250,
        ),
        KafkaMessageEnvelope(
            topic="order.confirmed",
            partition=0,
            offset=14,
            key="ord-kfk-err-02",
            value=json.dumps(
                {
                    "correlation_id": "ord-kfk-err-02",
                    "order_id": "SD-905",
                    "status": "error",
                    "actual_delay_ms": 310,
                    "detail": "Inventory reservation rejected by fulfillment worker",
                }
            ),
            expected_within_ms=5000,
            observed_delay_ms=310,
        ),
        # Healthy order.confirmed events (UI failed downstream for non-Kafka reasons)
        KafkaMessageEnvelope(
            topic="order.confirmed",
            partition=0,
            offset=15,
            key="ord-kfk-ok-01",
            value=json.dumps(
                {
                    "correlation_id": "ord-kfk-ok-01",
                    "order_id": "SD-906",
                    "status": "confirmed",
                    "actual_delay_ms": 120,
                    "detail": "order.confirmed committed within SLA (120ms)",
                }
            ),
            expected_within_ms=5000,
            observed_delay_ms=120,
        ),
        KafkaMessageEnvelope(
            topic="order.confirmed",
            partition=0,
            offset=16,
            key="ord-kfk-ok-02",
            value=json.dumps(
                {
                    "correlation_id": "ord-kfk-ok-02",
                    "order_id": "SD-907",
                    "status": "confirmed",
                    "actual_delay_ms": 185,
                    "detail": "order.confirmed committed within SLA (185ms)",
                }
            ),
            expected_within_ms=5000,
            observed_delay_ms=185,
        ),
    ]


def get_kafka_triage_cases() -> list[TriageBenchmarkRecord]:
    """Return 10 separate labeled cases exercising ``KafkaEventEvidenceProvider``."""
    return [
        # 3 missing order.confirmed events -> backend
        TriageBenchmarkRecord(
            case_id="kfk_missing_01",
            split="held_out",
            expected_category=FailureCategory.BACKEND,
            provenance="kafka_plugin_envelope_v1:missing_order_confirmed",
            triage_input=TriageInput(
                test_id="tests/e2e/test_checkout.py::test_complete_checkout_smoke",
                stacktrace="TimeoutError: waiting for confirmation header after finish click",
                correlation_id="ord-kfk-missing-01",
            ),
        ),
        TriageBenchmarkRecord(
            case_id="kfk_missing_02",
            split="held_out",
            expected_category=FailureCategory.BACKEND,
            provenance="kafka_plugin_envelope_v1:missing_order_confirmed",
            triage_input=TriageInput(
                test_id="tests/e2e/test_checkout.py::test_complete_checkout_smoke",
                stacktrace="AssertionError: Thank you banner missing on checkout-complete",
                correlation_id="ord-kfk-missing-02",
            ),
        ),
        TriageBenchmarkRecord(
            case_id="kfk_missing_03",
            split="held_out",
            expected_category=FailureCategory.BACKEND,
            provenance="kafka_plugin_envelope_v1:missing_order_confirmed",
            triage_input=TriageInput(
                test_id="tests/e2e/test_checkout.py::test_checkout_order_event",
                stacktrace="TimeoutError: confirmation receipt not rendered within 10s",
                correlation_id="ord-kfk-missing-03",
            ),
        ),
        # 3 late order.confirmed events -> backend
        TriageBenchmarkRecord(
            case_id="kfk_late_01",
            split="held_out",
            expected_category=FailureCategory.BACKEND,
            provenance="kafka_plugin_envelope_v1:late_order_confirmed",
            triage_input=TriageInput(
                test_id="tests/e2e/test_checkout.py::test_complete_checkout_smoke",
                stacktrace="TimeoutError: order confirmation spinner timed out at 5000ms",
                correlation_id="ord-kfk-late-01",
            ),
        ),
        TriageBenchmarkRecord(
            case_id="kfk_late_02",
            split="held_out",
            expected_category=FailureCategory.BACKEND,
            provenance="kafka_plugin_envelope_v1:late_order_confirmed",
            triage_input=TriageInput(
                test_id="tests/e2e/test_checkout.py::test_complete_checkout_smoke",
                stacktrace="TimeoutError: order confirmation UI timed out while broker lagged",
                correlation_id="ord-kfk-late-02",
            ),
        ),
        TriageBenchmarkRecord(
            case_id="kfk_late_03",
            split="held_out",
            expected_category=FailureCategory.BACKEND,
            provenance="kafka_plugin_envelope_v1:late_order_confirmed",
            triage_input=TriageInput(
                test_id="tests/e2e/test_checkout.py::test_complete_checkout_smoke",
                stacktrace="TimeoutError: order status stayed pending after checkout Finish",
                correlation_id="ord-kfk-late-03",
            ),
        ),
        # 2 malformed / error order.confirmed payloads -> backend
        TriageBenchmarkRecord(
            case_id="kfk_err_01",
            split="held_out",
            expected_category=FailureCategory.BACKEND,
            provenance="kafka_plugin_envelope_v1:malformed_json_payload",
            triage_input=TriageInput(
                test_id="tests/e2e/test_checkout.py::test_checkout_order_event",
                stacktrace="RuntimeError: order confirmation stream failed to update UI",
                correlation_id="ord-kfk-err-01",
            ),
        ),
        TriageBenchmarkRecord(
            case_id="kfk_err_02",
            split="held_out",
            expected_category=FailureCategory.BACKEND,
            provenance="kafka_plugin_envelope_v1:error_status_event",
            triage_input=TriageInput(
                test_id="tests/e2e/test_checkout.py::test_checkout_order_event",
                stacktrace="AssertionError: expected confirmation page, saw error state",
                correlation_id="ord-kfk-err-02",
            ),
        ),
        # 2 healthy order.confirmed events where failure is UI locator or UI assertion
        TriageBenchmarkRecord(
            case_id="kfk_ok_loc_01",
            split="held_out",
            expected_category=FailureCategory.LOCATOR,
            provenance="kafka_plugin_envelope_v1:healthy_event_locator_drift",
            triage_input=TriageInput(
                test_id="tests/e2e/test_checkout.py::test_complete_checkout_smoke",
                stacktrace="TimeoutError: waiting for locator('#back-to-products') exceeded 5000ms",
                correlation_id="ord-kfk-ok-01",
            ),
        ),
        TriageBenchmarkRecord(
            case_id="kfk_ok_assert_02",
            split="held_out",
            expected_category=FailureCategory.ASSERTION,
            provenance="kafka_plugin_envelope_v1:healthy_event_assertion_mismatch",
            is_ambiguous=True,
            triage_input=TriageInput(
                test_id="tests/e2e/test_checkout.py::test_complete_checkout_smoke",
                stacktrace=(
                    "AssertionError: expect(locator('.complete-header')).to_have_text("
                    "'Order Confirmed!') failed; received 'Thank you for your order!'"
                ),
                correlation_id="ord-kfk-ok-02",
            ),
        ),
    ]
