"""Small demo producer/consumer CLI for the optional Docker Compose `kafka` profile.

Publishes sample `order.confirmed` events paired with SauceDemo checkout flows
to Redpanda/Kafka (or runs offline with `--dry-run` for unit verification).
"""

from __future__ import annotations

import argparse
import json
import os
import sys

from healtriage.agents.kafka_plugin import (
    KafkaMessageEnvelope,
    KafkaOrderEvent,
    parse_kafka_message,
)


def build_sample_order_events() -> list[KafkaOrderEvent]:
    """Return deterministic sample ``order.confirmed`` payloads."""
    return [
        KafkaOrderEvent(
            correlation_id="ord-demo-ok-001",
            order_id="SAUCE-1001",
            status="confirmed",
            actual_delay_ms=140,
            detail="SauceDemo checkout completed and order.confirmed committed",
        ),
        KafkaOrderEvent(
            correlation_id="ord-demo-late-002",
            order_id="SAUCE-1002",
            status="late",
            actual_delay_ms=9200,
            detail="Payment gateway delayed order.confirmed beyond 5000ms SLA",
        ),
    ]


def run_dry_demo() -> int:
    """Validate event serialization and Kafka envelope parsing without a live broker."""
    events = build_sample_order_events()
    for idx, ev in enumerate(events):
        raw_payload = ev.model_dump_json()
        env = KafkaMessageEnvelope(
            topic="order.confirmed",
            partition=0,
            offset=idx,
            key=ev.correlation_id,
            value=raw_payload,
            observed_delay_ms=ev.actual_delay_ms,
        )
        parsed = parse_kafka_message(
            env.value,
            topic=env.topic,
            fallback_correlation_id=env.key,
            expected_within_ms=env.expected_within_ms,
            observed_delay_ms=env.observed_delay_ms,
            is_simulated=True,
            source="kafka_dry_run",
        )
        assert parsed is not None
        print(f"[kafka-demo:dry-run] {parsed.correlation_id} -> {parsed.status.value}")
    return 0


def run_live_broker_demo(bootstrap_servers: str, topic: str = "order.confirmed") -> int:
    """Publish sample order.confirmed events to Redpanda/Kafka and flush."""
    from confluent_kafka import Producer

    producer = Producer({"bootstrap.servers": bootstrap_servers})
    for ev in build_sample_order_events():
        producer.produce(
            topic=topic,
            key=ev.correlation_id.encode("utf-8"),
            value=json.dumps(ev.model_dump(mode="json")).encode("utf-8"),
        )
        print(f"[kafka-demo] produced {ev.correlation_id} -> topic={topic}")
    producer.flush(timeout=10.0)
    return 0


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for ``python -m healtriage.engine.kafka_demo``."""
    parser = argparse.ArgumentParser(
        description="HealTriage-QA Kafka order.confirmed demo producer"
    )
    parser.add_argument("--dry-run", action="store_true", help="Run offline serialization check")
    parser.add_argument("--topic", default="order.confirmed", help="Target Kafka topic")
    parser.add_argument(
        "--bootstrap",
        default=os.getenv("KAFKA_BOOTSTRAP_SERVERS", "redpanda:9092"),
        help="Kafka/Redpanda bootstrap servers",
    )
    args = parser.parse_args(argv)

    if args.dry_run:
        return run_dry_demo()
    return run_live_broker_demo(args.bootstrap, topic=args.topic)


if __name__ == "__main__":
    sys.exit(main())
