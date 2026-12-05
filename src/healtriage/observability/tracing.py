"""OpenTelemetry span tracing with zero-dependency local JSONL default."""

from __future__ import annotations

import json
import os
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import (
    BatchSpanProcessor,
    ConsoleSpanExporter,
    SimpleSpanProcessor,
    SpanExporter,
    SpanExportResult,
)


class JSONLSpanExporter(SpanExporter):
    """Append OpenTelemetry spans to a local JSONL file for offline inspection."""

    def __init__(self, output_path: Path) -> None:
        self.output_path = Path(output_path)
        self.output_path.parent.mkdir(parents=True, exist_ok=True)

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        lines: list[str] = []
        for span in spans:
            ctx = span.context
            start_ns = span.start_time or 0
            end_ns = span.end_time or start_ns
            duration_ms = round(max(0, end_ns - start_ns) / 1_000_000.0, 3)
            attrs: dict[str, Any] = {}
            if span.attributes:
                for k, v in span.attributes.items():
                    if isinstance(v, str | int | float | bool):
                        attrs[str(k)] = v
                    else:
                        attrs[str(k)] = str(v)

            record = {
                "name": span.name,
                "trace_id": f"{ctx.trace_id:032x}" if ctx is not None else "",
                "span_id": f"{ctx.span_id:016x}" if ctx is not None else "",
                "parent_span_id": (
                    f"{span.parent.span_id:016x}" if span.parent is not None else None
                ),
                "status": span.status.status_code.name,
                "duration_ms": duration_ms,
                "attributes": attrs,
            }
            lines.append(json.dumps(record, sort_keys=True))

        if lines:
            with self.output_path.open("a", encoding="utf-8") as fh:
                fh.write("\n".join(lines) + "\n")
        return SpanExportResult.SUCCESS

    def shutdown(self) -> None:
        return None


_TRACER_INITIALIZED = False


def configure_tracing(
    *,
    service_name: str = "healtriage-qa",
    jsonl_path: Path | None = None,
    enable_console: bool = False,
) -> TracerProvider:
    """Configure an OpenTelemetry TracerProvider with local JSONL and optional OTLP."""
    global _TRACER_INITIALIZED
    resource = Resource.create({"service.name": service_name})
    provider = TracerProvider(resource=resource)

    target_jsonl = jsonl_path or Path(os.getenv("HEALTRIAGE_OTEL_JSONL", "data/traces.jsonl"))
    provider.add_span_processor(SimpleSpanProcessor(JSONLSpanExporter(target_jsonl)))

    if enable_console:
        provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter()))

    otlp_endpoint = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", "").strip()
    if otlp_endpoint:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

        provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=otlp_endpoint)))

    trace.set_tracer_provider(provider)
    _TRACER_INITIALIZED = True
    return provider


def get_tracer(name: str = "healtriage") -> trace.Tracer:
    """Return an OpenTelemetry tracer (using active provider or default proxy)."""
    return trace.get_tracer(name)
