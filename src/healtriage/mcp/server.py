"""Stdio-only, read-only-by-default MCP server exposing HealTriage-QA tools."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sqlite3
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import mcp.types as mcp_types
from mcp.client.stdio import get_default_environment
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server
from pydantic import BaseModel, ValidationError

from healtriage.agents.healing import generate_git_diff_patch
from healtriage.agents.risk_selection import RiskSelectionAgent, RiskSelectionRequest
from healtriage.cli import default_repo_test_universe
from healtriage.knowledge.store import KnowledgeStore
from healtriage.mcp.schemas import (
    MAX_MCP_RESPONSE_BYTES,
    ExplainDecisionInput,
    GetFailureAnalysisInput,
    GetQualityReportInput,
    HealLocatorInput,
    SearchSimilarFailuresInput,
    SelectTestsInput,
    wrap_untrusted_text,
)
from healtriage.observability.logging import configure_logging, set_log_stderr
from healtriage.observability.tracing import get_tracer
from healtriage.validation.sanitizer import PIIRedactor


@dataclass(frozen=True)
class MCPServerContext:
    """Isolated runtime stores & flags for a single ``healtriage-mcp`` server instance."""

    knowledge_db: Path
    benchmarks_db: Path
    allow_write: bool = False
    redactor: PIIRedactor = field(default_factory=PIIRedactor)

    def open_store(self) -> KnowledgeStore:
        """Open a fresh ``KnowledgeStore`` on the configured SQLite database."""
        return KnowledgeStore(
            db_path=self.knowledge_db,
            index_path=self.knowledge_db.with_suffix(".faiss"),
            redactor=self.redactor,
        )


def _cap_json_payload(payload: dict[str, Any], *, max_bytes: int = MAX_MCP_RESPONSE_BYTES) -> str:
    """Serialize response JSON and enforce a hard byte ceiling cleanly."""
    encoded = json.dumps(payload, indent=2, ensure_ascii=True)
    if len(encoded.encode("utf-8")) <= max_bytes:
        return encoded
    trimmed: dict[str, Any] = {
        "truncated": True,
        "max_bytes": max_bytes,
    }
    for key, val in payload.items():
        candidate = dict(trimmed)
        candidate[key] = val
        if len(json.dumps(candidate, indent=2, ensure_ascii=True).encode("utf-8")) <= max_bytes:
            trimmed[key] = val
    return json.dumps(trimmed, indent=2, ensure_ascii=True)


def _query_quality_snapshot(
    *,
    ctx: MCPServerContext,
    store: KnowledgeStore,
    period_days: int,
    include_feedback: bool,
) -> dict[str, Any]:
    """Compute exact quality numbers from SQLite without fabricating missing metrics."""
    bench_runs: list[dict[str, Any]] = []
    if ctx.benchmarks_db.is_file():
        with sqlite3.connect(ctx.benchmarks_db) as conn:
            has_table = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='benchmark_runs'"
            ).fetchone()
            if has_table is not None:
                rows = conn.execute(
                    """
                    SELECT run_id, timestamp, baseline_name, provider, total_cases,
                           valid_sanity_cases, heal_success_rate, false_heal_rate,
                           abstention_rate, triage_accuracy, triage_heldout_macro_f1,
                           avg_latency_ms
                    FROM benchmark_runs
                    ORDER BY timestamp DESC LIMIT 20
                    """
                ).fetchall()
                for row in rows:
                    bench_runs.append(
                        {
                            "run_id": str(row[0]),
                            "timestamp": str(row[1]),
                            "baseline_name": str(row[2]),
                            "provider": str(row[3]),
                            "total_cases": int(row[4]),
                            "valid_sanity_cases": int(row[5]),
                            "heal_success_rate": row[6],
                            "false_heal_rate": row[7],
                            "abstention_rate": row[8],
                            "triage_accuracy": row[9],
                            "triage_heldout_macro_f1": row[10],
                            "avg_latency_ms": float(row[11]),
                        }
                    )

    failures = store.list_failures()
    category_counts: dict[str, int] = {}
    for failure in failures:
        category_counts[failure.category.value] = category_counts.get(failure.category.value, 0) + 1

    reviews = store.list_human_reviews(status="pending", limit=50)
    audits = store.list_threshold_audits(limit=20) if include_feedback else []
    feedback = store.list_feedback_events(limit=500) if include_feedback else []

    return {
        "source_note": (
            "Computed directly from local SQLite benchmark/knowledge stores (not prod CI)."
        ),
        "period_days": period_days,
        "failure_count": len(failures),
        "failure_category_mix": category_counts,
        "pending_human_reviews": len(reviews),
        "benchmark_runs": bench_runs,
        "feedback_summary": {
            "total_events": len(feedback),
            "threshold_audits": [a.model_dump(mode="json") for a in audits[-5:]],
        }
        if include_feedback
        else {"status": "omitted_by_request"},
    }


def _handle_get_failure_analysis(
    args: GetFailureAnalysisInput, ctx: MCPServerContext, store: KnowledgeStore
) -> tuple[str, dict[str, Any]]:
    failure = store.get_failure(args.failure_id)
    if failure is None:
        return "not_found", {
            "error": "not_found",
            "failure_id": args.failure_id,
            "message": f"No failure record found for failure_id={args.failure_id}",
        }
    return "ok", {
        "failure_id": failure.failure_id,
        "test_id": failure.test_id,
        "category": failure.category.value,
        "created_at": failure.created_at.isoformat(),
        "summary": wrap_untrusted_text(failure.summary_text, redactor=ctx.redactor).model_dump(),
        "recommended_action": wrap_untrusted_text(
            failure.recommended_action, redactor=ctx.redactor
        ).model_dump(),
    }


def _handle_heal_locator(
    args: HealLocatorInput, ctx: MCPServerContext, store: KnowledgeStore
) -> tuple[str, dict[str, Any]]:
    if args.apply_patch and not ctx.allow_write:
        return "rejected_write", {
            "error": "read_only_server",
            "message": (
                "healtriage-mcp runs read-only by default; start with --allow-write to apply "
                "patches."
            ),
            "writes_performed": False,
        }

    if args.decision_id is not None:
        dec = store.get_decision(args.decision_id)
        if dec is None:
            return "not_found", {
                "error": "not_found",
                "decision_id": args.decision_id,
                "message": f"No heal decision found for decision_id={args.decision_id}",
                "writes_performed": False,
            }
        return "ok", {
            "mode": "proposal_only",
            "writes_performed": False,
            "decision_id": dec.decision_id,
            "decision": dec.decision,
            "confidence": dec.confidence,
            "model": dec.model,
            "why": wrap_untrusted_text(dec.why, redactor=ctx.redactor).model_dump(),
            "recommendation": wrap_untrusted_text(
                dec.recommendation, redactor=ctx.redactor
            ).model_dump(),
            "validation_passed": dec.validation_results.passed if dec.validation_results else None,
        }

    assert args.locator_key is not None
    mem = store.get_accepted_memory_locators(
        original_locator=args.locator_key, page_name=args.page_name
    )
    if mem:
        top = mem[0]
        patch = generate_git_diff_patch(
            source_file=f"page_object_{args.page_name}",
            original_locator=args.locator_key,
            new_locator=top.proposed_locator,
        )
        return "ok", {
            "mode": "proposal_only",
            "writes_performed": False,
            "source": "accepted_locator_memory",
            "original_locator": args.locator_key,
            "proposed_locator": top.proposed_locator,
            "confidence": top.confidence,
            "accept_count": top.accept_count,
            "git_diff_patch": wrap_untrusted_text(patch, redactor=ctx.redactor).model_dump(),
        }

    fp_row = store.get_fingerprint(locator_key=args.locator_key, page_name=args.page_name)
    if fp_row is not None:
        fp, dom_excerpt = fp_row
        return "ok", {
            "mode": "proposal_only",
            "writes_performed": False,
            "source": "element_fingerprint_only",
            "original_locator": args.locator_key,
            "proposed_locator": None,
            "note": "Live Playwright validation required before emitting a verified heal patch.",
            "fingerprint": fp.model_dump(),
            "stored_dom": wrap_untrusted_text(
                dom_excerpt, redactor=ctx.redactor, max_chars=500
            ).model_dump(),
        }

    return "not_found", {
        "error": "not_found",
        "locator_key": args.locator_key,
        "page_name": args.page_name,
        "writes_performed": False,
        "message": "No stored heal decision, accepted memory, or fingerprint matched.",
    }


def _handle_select_tests(
    args: SelectTestsInput, ctx: MCPServerContext, store: KnowledgeStore
) -> tuple[str, dict[str, Any]]:
    universe = default_repo_test_universe()
    changed_files: list[str] = []
    id_set = set(args.changed_test_ids)
    for meta in universe:
        short_id = Path(meta.node_id).stem
        if short_id in id_set or meta.node_id in id_set:
            changed_files.extend(meta.covered_files[:1])
    agent = RiskSelectionAgent(universe=universe, knowledge_store=store)
    result = agent.select(
        RiskSelectionRequest(
            diff_ref=args.change_id,
            changed_files=changed_files,
            budget_tests=args.budget_tests,
        )
    )
    return "ok", {
        "change_id": args.change_id,
        "selected_count": result.selected_count,
        "total_tests": result.total_tests,
        "estimated_time_saved_pct": result.estimated_time_saved_pct,
        "fallback_reason": result.fallback_reason,
        "selected_tests": [
            {
                "node_id": item.node_id,
                "risk_score": item.risk_score,
                "reason": wrap_untrusted_text(item.reason, redactor=ctx.redactor).model_dump(),
            }
            for item in result.ranked_tests
            if item.selected
        ],
    }


def _handle_explain_decision(
    args: ExplainDecisionInput, ctx: MCPServerContext, store: KnowledgeStore
) -> tuple[str, dict[str, Any]]:
    record = store.get_decision(args.decision_id)
    if record is None:
        return "not_found", {
            "error": "not_found",
            "decision_id": args.decision_id,
            "message": f"No ExplainabilityRecord found for decision_id={args.decision_id}",
        }
    return "ok", {
        "decision_id": record.decision_id,
        "timestamp": record.timestamp.isoformat(),
        "agent_name": record.agent_name,
        "decision": record.decision,
        "confidence": record.confidence,
        "model": record.model,
        "prompt_version": record.prompt_version,
        "cost_usd": record.cost_usd,
        "latency_ms": record.latency_ms,
        "why": wrap_untrusted_text(record.why, redactor=ctx.redactor).model_dump(),
        "recommendation": wrap_untrusted_text(
            record.recommendation, redactor=ctx.redactor
        ).model_dump(),
        "evidence": [
            {
                "source": ev.source,
                "summary": wrap_untrusted_text(ev.summary, redactor=ctx.redactor).model_dump(),
            }
            for ev in record.evidence
        ],
    }


def _handle_search_similar_failures(
    args: SearchSimilarFailuresInput, ctx: MCPServerContext, store: KnowledgeStore
) -> tuple[str, dict[str, Any]]:
    matches = store.search_similar(
        args.query_text,
        top_k=args.top_k,
        min_similarity=args.min_similarity,
    )
    return "ok", {
        "query": wrap_untrusted_text(args.query_text, redactor=ctx.redactor).model_dump(),
        "vector_backend": store.active_vector_backend,
        "match_count": len(matches),
        "matches": [
            {
                "failure_id": m.failure_id,
                "test_id": m.test_id,
                "category": m.category.value,
                "similarity": m.similarity,
                "summary": wrap_untrusted_text(m.summary_text, redactor=ctx.redactor).model_dump(),
                "recommended_action": wrap_untrusted_text(
                    m.recommended_action, redactor=ctx.redactor
                ).model_dump(),
            }
            for m in matches
        ],
    }


def _handle_get_quality_report(
    args: GetQualityReportInput, ctx: MCPServerContext, store: KnowledgeStore
) -> tuple[str, dict[str, Any]]:
    snapshot = _query_quality_snapshot(
        ctx=ctx,
        store=store,
        period_days=args.period_days,
        include_feedback=args.include_feedback,
    )
    return "ok", snapshot


@dataclass(frozen=True)
class ToolSpec:
    """Declarative binding of MCP tool metadata, Pydantic input model, and handler."""

    name: str
    description: str
    input_model: type[BaseModel]
    handler: Callable[[Any, MCPServerContext, KnowledgeStore], tuple[str, dict[str, Any]]]


TOOL_REGISTRY: tuple[ToolSpec, ...] = (
    ToolSpec(
        name="get_failure_analysis",
        description=(
            "Inspect a stored failure record by safe failure_id (read-only, untrusted-wrapped)."
        ),
        input_model=GetFailureAnalysisInput,
        handler=_handle_get_failure_analysis,
    ),
    ToolSpec(
        name="heal_locator",
        description=(
            "Propose a locator heal + unified git-diff patch without modifying repository files."
        ),
        input_model=HealLocatorInput,
        handler=_handle_heal_locator,
    ),
    ToolSpec(
        name="select_tests",
        description=(
            "Select high-risk tests for a change_id and changed_test_ids within a test budget."
        ),
        input_model=SelectTestsInput,
        handler=_handle_select_tests,
    ),
    ToolSpec(
        name="explain_decision",
        description="Retrieve an ExplainabilityRecord by decision_id with wrapped evidence.",
        input_model=ExplainDecisionInput,
        handler=_handle_explain_decision,
    ),
    ToolSpec(
        name="search_similar_failures",
        description=(
            "Search historically similar redacted failure records via the local vector index."
        ),
        input_model=SearchSimilarFailuresInput,
        handler=_handle_search_similar_failures,
    ),
    ToolSpec(
        name="get_quality_report",
        description=(
            "Return persisted quality, benchmark, failure-mix, and feedback metrics from SQLite."
        ),
        input_model=GetQualityReportInput,
        handler=_handle_get_quality_report,
    ),
)

_TOOL_BY_NAME: dict[str, ToolSpec] = {spec.name: spec for spec in TOOL_REGISTRY}


def invoke_tool_sync(
    tool_name: str,
    arguments: dict[str, Any],
    ctx: MCPServerContext,
) -> tuple[bool, dict[str, Any]]:
    """Validate inputs, execute one MCP tool handler, emit OTel span & SQLite telemetry."""
    tracer = get_tracer("healtriage.mcp")
    t0 = time.perf_counter()
    spec = _TOOL_BY_NAME.get(tool_name)
    store = ctx.open_store()

    with tracer.start_as_current_span(f"healtriage.mcp.{tool_name}") as span:
        span.set_attribute("mcp.tool_name", tool_name)
        span.set_attribute("mcp.read_only", not ctx.allow_write)
        if spec is None:
            latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            store.record_mcp_call(tool_name=tool_name, status="unknown_tool", latency_ms=latency_ms)
            span.set_attribute("mcp.status", "unknown_tool")
            return False, {"error": "unknown_tool", "tool_name": tool_name}

        try:
            parsed = spec.input_model.model_validate(arguments)
        except ValidationError as exc:
            latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            store.record_mcp_call(
                tool_name=tool_name, status="validation_error", latency_ms=latency_ms
            )
            span.set_attribute("mcp.status", "validation_error")
            return False, {
                "error": "validation_error",
                "tool_name": tool_name,
                "details": str(exc.errors()[0].get("msg", "validation failed")),
            }

        try:
            status, result = spec.handler(parsed, ctx, store)
        except Exception as exc:  # pragma: no cover - defensive boundary
            latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            store.record_mcp_call(tool_name=tool_name, status="error", latency_ms=latency_ms)
            span.set_attribute("mcp.status", "error")
            return False, {"error": "internal_error", "message": str(exc)}

        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        store.record_mcp_call(tool_name=tool_name, status=status, latency_ms=latency_ms)
        span.set_attribute("mcp.status", status)
        is_error = status in {"rejected_write", "validation_error", "unknown_tool", "error"}
        return not is_error, result


def create_mcp_server(ctx: MCPServerContext) -> Server[Any]:
    """Create the configured MCP lowlevel ``Server`` bound to ``ctx``."""
    server: Server[Any] = Server("healtriage-mcp")
    tools_payload = [
        mcp_types.Tool(
            name=spec.name,
            description=spec.description,
            inputSchema=spec.input_model.model_json_schema(),
        )
        for spec in TOOL_REGISTRY
    ]

    async def _list_tools_handler(_req: mcp_types.ListToolsRequest) -> mcp_types.ServerResult:
        return mcp_types.ServerResult(mcp_types.ListToolsResult(tools=tools_payload))

    async def _call_tool_handler(req: mcp_types.CallToolRequest) -> mcp_types.ServerResult:
        name = req.params.name
        arguments = dict(req.params.arguments or {})
        ok, payload = invoke_tool_sync(name, arguments, ctx)
        text = _cap_json_payload(payload)
        return mcp_types.ServerResult(
            mcp_types.CallToolResult(
                content=[mcp_types.TextContent(type="text", text=text)],
                isError=not ok,
            )
        )

    server.request_handlers[mcp_types.ListToolsRequest] = _list_tools_handler
    server.request_handlers[mcp_types.CallToolRequest] = _call_tool_handler
    return server


async def run_stdio_server(ctx: MCPServerContext) -> None:
    """Serve ``healtriage-mcp`` strictly over stdin/stdout (zero network listener)."""
    server = create_mcp_server(ctx)
    async with stdio_server() as (read_stream, write_stream):
        await server.run(
            read_stream,
            write_stream,
            server.create_initialization_options(),
        )


def build_stripped_server_env(*, extra_env: dict[str, str] | None = None) -> dict[str, str]:
    """Return a minimal subprocess environment stripping all API keys and tokens."""
    stripped = get_default_environment()
    for extra_key in (
        "PYTHONUTF8",
        "PYTHONIOENCODING",
        "KMP_DUPLICATE_LIB_OK",
        "HEALTRIAGE_VECTOR_BACKEND",
        "HEALTRIAGE_LLM_PROVIDER",
    ):
        val = os.environ.get(extra_key)
        if val:
            stripped[extra_key] = val
    stripped.setdefault("PYTHONUTF8", "1")
    stripped.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")
    stripped.setdefault("HEALTRIAGE_VECTOR_BACKEND", "numpy")
    if extra_env:
        stripped.update(extra_env)
    return stripped


def build_parser() -> argparse.ArgumentParser:
    """Build CLI arguments for ``healtriage-mcp``."""
    parser = argparse.ArgumentParser(
        prog="healtriage-mcp",
        description="Read-only-by-default stdio MCP server for HealTriage-QA",
    )
    parser.add_argument(
        "--knowledge-db",
        default="data/knowledge.db",
        help="Path to SQLite KnowledgeStore database",
    )
    parser.add_argument(
        "--benchmarks-db",
        default="data/benchmarks.db",
        help="Path to SQLite benchmarks database",
    )
    parser.add_argument(
        "--allow-write",
        action="store_true",
        default=False,
        help="Explicit opt-in flag allowing patch writes (off by default)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for ``healtriage-mcp``."""
    set_log_stderr(True)
    configure_logging(use_stderr=True)
    args = build_parser().parse_args(argv)
    ctx = MCPServerContext(
        knowledge_db=Path(args.knowledge_db),
        benchmarks_db=Path(args.benchmarks_db),
        allow_write=bool(args.allow_write),
    )
    asyncio.run(run_stdio_server(ctx))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
