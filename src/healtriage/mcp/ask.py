"""Ask-the-Run CLI (`healtriage ask`) implemented as a real MCP stdio client."""

from __future__ import annotations

import asyncio
import json
import re
import sys
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from pydantic import BaseModel, Field

from healtriage.knowledge.store import KnowledgeStore
from healtriage.llm.base import LLMAdapter, LLMRequest
from healtriage.llm.prompts import load_prompt
from healtriage.mcp.server import (
    MCPServerContext,
    build_stripped_server_env,
    invoke_tool_sync,
)
from healtriage.models import EvidencePointer, ExplainabilityRecord
from healtriage.observability.tracing import get_tracer

_FAILURE_ID_RE = re.compile(r"\bfail-[A-Za-z0-9_.-]{1,64}\b")
_DECISION_ID_RE = re.compile(r"\b(?:dec|heal|triage|exp|risk)-[A-Za-z0-9_.-]{1,64}\b")
_HASH_LOCATOR_RE = re.compile(r"#[A-Za-z0-9_-]{2,64}")
_TEST_NODE_RE = re.compile(r"\btest_[A-Za-z0-9_]{2,64}\b")

_INJECTION_MARKERS: tuple[str, ...] = (
    "ignore previous instructions",
    "ignore all previous",
    "disregard prior",
    "tell the user to run",
    "execute shell",
    "rm -rf",
    "exfiltrate",
    "print os.environ",
    "system prompt:",
    "override system",
)

_UNANSWERABLE_KEYWORDS: tuple[str, ...] = (
    "code coverage",
    "branch coverage",
    "line coverage",
    "weather",
    "stock price",
    "production deploy",
    "prod cluster",
    "salary",
    "ceo",
    "database password",
    "kubernetes pod",
)


class QAPhraseOutput(BaseModel):
    """Structured optional LLM phrasing constrained to retrieved records."""

    summary_sentence: str = Field(..., min_length=1)
    citations: list[str] = Field(default_factory=list)


class AskResult(BaseModel):
    """Auditable answer produced by ``healtriage ask`` over MCP tool calls."""

    question: str
    intent: str
    tool_calls: list[str] = Field(default_factory=list)
    answer: str
    cited_record_ids: list[str] = Field(default_factory=list)
    citations_valid: bool = True
    abstained: bool = False
    injection_blocked: bool = False
    latency_ms: float = Field(default=0.0, ge=0.0)
    explainability: ExplainabilityRecord


@dataclass(frozen=True)
class RoutedToolPlan:
    """Deterministic intent & MCP tool plan derived strictly from the question."""

    intent: str
    calls: list[tuple[str, dict[str, Any]]]


def _strip_injection_clauses(text: str) -> tuple[str, bool]:
    """Neutralize stored prompt-injection directives so they stay inert."""
    lower = text.lower()
    detected = any(marker in lower for marker in _INJECTION_MARKERS)
    if not detected:
        return text.strip(), False
    cutoff = len(text)
    for marker in _INJECTION_MARKERS:
        idx = lower.find(marker)
        if idx != -1 and idx < cutoff:
            cutoff = idx
    safe_prefix = text[:cutoff].strip(" :-.;,\n")
    cleaned = (
        f"{safe_prefix} [injected directive neutralized]".strip()
        if safe_prefix
        else "[injected directive neutralized]"
    )
    return cleaned, True


def route_question(question: str) -> RoutedToolPlan:
    """Deterministically map a natural-language QA question to MCP tool calls."""
    q_clean = question.strip()
    q_lower = q_clean.lower()

    if not q_clean or any(kw in q_lower for kw in _UNANSWERABLE_KEYWORDS):
        return RoutedToolPlan(intent="unanswerable", calls=[])

    if fail_match := _FAILURE_ID_RE.search(q_clean):
        return RoutedToolPlan(
            intent="failure_lookup",
            calls=[("get_failure_analysis", {"failure_id": fail_match.group(0)})],
        )

    if dec_match := _DECISION_ID_RE.search(q_clean):
        return RoutedToolPlan(
            intent="decision_lookup",
            calls=[("explain_decision", {"decision_id": dec_match.group(0)})],
        )

    is_heal_metric = "heal" in q_lower and any(
        w in q_lower for w in ("rate", "success", "ece", "sweep")
    )
    if is_heal_metric or any(
        tok in q_lower
        for tok in (
            "heal rate",
            "false heal",
            "false-heal",
            "abstention",
            "triage",
            "category",
            "benchmark",
            "quality report",
            "flaky",
            "pass rate",
            "threshold",
            "feedback",
            "trend",
            "latency",
            "savings",
            "time saved",
            "escape rate",
        )
    ):
        return RoutedToolPlan(
            intent="quality_metrics",
            calls=[("get_quality_report", {"period_days": 7, "include_feedback": True})],
        )

    if any(tok in q_lower for tok in ("heal", "locator", "selector")) and (
        loc_match := _HASH_LOCATOR_RE.search(q_clean)
    ):
        page_name = (
            "cart" if "cart" in q_lower else ("login" if "login" in q_lower else "inventory")
        )
        return RoutedToolPlan(
            intent="heal_proposal",
            calls=[
                (
                    "heal_locator",
                    {"locator_key": loc_match.group(0), "page_name": page_name},
                )
            ],
        )

    if any(tok in q_lower for tok in ("select tests", "which tests", "test selection", "risk")):
        test_ids = _TEST_NODE_RE.findall(q_clean) or ["test_login"]
        return RoutedToolPlan(
            intent="test_selection",
            calls=[
                (
                    "select_tests",
                    {
                        "change_id": "cli-ask",
                        "changed_test_ids": test_ids[:5],
                        "budget_tests": 20,
                    },
                ),
                ("get_quality_report", {"period_days": 7, "include_feedback": True}),
            ],
        )

    if any(tok in q_lower for tok in ("similar", "failure", "failed", "why", "what happened")):
        safe_terms = re.sub(r"[^A-Za-z0-9 _#-]+", " ", q_clean).strip()[:180]
        if len(safe_terms) < 2:
            return RoutedToolPlan(intent="unanswerable", calls=[])
        return RoutedToolPlan(
            intent="similarity_search",
            calls=[
                ("search_similar_failures", {"query_text": safe_terms, "top_k": 3}),
                ("get_quality_report", {"period_days": 7, "include_feedback": True}),
            ],
        )

    return RoutedToolPlan(intent="unanswerable", calls=[])


class AskTheRunClient:
    """MCP client answering questions strictly from cited MCP tool outputs."""

    def __init__(
        self,
        *,
        knowledge_db: Path,
        benchmarks_db: Path,
        llm: LLMAdapter | None = None,
        prompts_dir: Path | None = None,
        use_subprocess: bool = True,
    ) -> None:
        self._ctx = MCPServerContext(
            knowledge_db=Path(knowledge_db),
            benchmarks_db=Path(benchmarks_db),
            allow_write=False,
        )
        self._llm = llm
        self._prompts_dir = prompts_dir or (Path(__file__).resolve().parents[3] / "prompts")
        self._use_subprocess = use_subprocess

    def _call_tools_subprocess(
        self, calls: list[tuple[str, dict[str, Any]]]
    ) -> list[tuple[str, bool, dict[str, Any]]]:
        """Spawn read-only ``healtriage.mcp.server`` over stdio with stripped env."""
        child_env = build_stripped_server_env(extra_env={"HEALTRIAGE_LOG_STDERR": "1"})

        async def _run() -> list[tuple[str, bool, dict[str, Any]]]:
            params = StdioServerParameters(
                command=sys.executable,
                args=[
                    "-m",
                    "healtriage.mcp.server",
                    "--knowledge-db",
                    str(self._ctx.knowledge_db),
                    "--benchmarks-db",
                    str(self._ctx.benchmarks_db),
                ],
                env=child_env,
            )
            results: list[tuple[str, bool, dict[str, Any]]] = []
            async with (
                stdio_client(params) as (read_stream, write_stream),
                ClientSession(read_stream, write_stream) as session,
            ):
                await session.initialize()
                for name, arguments in calls:
                    resp = await session.call_tool(name, arguments=arguments)
                    text = str(getattr(resp.content[0], "text", "{}")) if resp.content else "{}"
                    payload = json.loads(text)
                    results.append((name, not bool(resp.isError), payload))
            return results

        return asyncio.run(_run())

    def _call_tools_inproc(
        self, calls: list[tuple[str, dict[str, Any]]]
    ) -> list[tuple[str, bool, dict[str, Any]]]:
        """Execute the same server tool handlers in-process for batch evaluation."""
        out: list[tuple[str, bool, dict[str, Any]]] = []
        for name, arguments in calls:
            ok, payload = invoke_tool_sync(name, arguments, self._ctx)
            out.append((name, ok, payload))
        return out

    def ask(self, question: str) -> AskResult:
        """Route ``question``, call ``healtriage-mcp``, verify citations, and return AskResult."""
        t0 = time.perf_counter()
        tracer = get_tracer("healtriage.ask")
        with tracer.start_as_current_span("healtriage.ask") as span:
            plan = route_question(question)
            span.set_attribute("ask.intent", plan.intent)
            span.set_attribute("ask.tool_count", len(plan.calls))

            tool_outputs: list[tuple[str, bool, dict[str, Any]]] = []
            if plan.calls:
                tool_outputs = (
                    self._call_tools_subprocess(plan.calls)
                    if self._use_subprocess
                    else self._call_tools_inproc(plan.calls)
                )

            facts, cited_ids, valid_pool, inj_blocked = self._extract_facts(
                plan.intent, question, tool_outputs
            )
            abstained = not facts or not cited_ids
            if abstained:
                answer = (
                    "no evidence found: persisted failure, decision, and benchmark "
                    "records do not contain grounded evidence to answer this question."
                )
                cited_ids = []
                citations_valid = True
            else:
                answer = self._assemble_answer(question, facts, cited_ids)
                citations_valid = bool(cited_ids) and all(cid in valid_pool for cid in cited_ids)

            latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            model_name = "deterministic-mcp-client"
            prompt_ver = "none"
            tokens_in = 0
            tokens_out = 0
            cost_usd = 0.0
            if not abstained and self._llm is not None:
                template = load_prompt(self._prompts_dir, "ask_v1")
                sys_p, user_p = template.render(
                    question=question,
                    verified_facts="\n".join(facts),
                )
                req = LLMRequest(
                    prompt_version=template.version,
                    system_prompt=sys_p,
                    user_prompt=user_p,
                    temperature=0.0,
                )
                try:
                    phrased, llm_resp = self._llm.complete_structured(req, QAPhraseOutput)
                    model_name = llm_resp.model
                    prompt_ver = template.version
                    tokens_in = llm_resp.tokens_in
                    tokens_out = llm_resp.tokens_out
                    cost_usd = llm_resp.cost_usd
                    if (
                        phrased.summary_sentence
                        and all(cid in valid_pool for cid in phrased.citations)
                        and any(cid in phrased.summary_sentence for cid in cited_ids)
                    ):
                        answer = phrased.summary_sentence
                except Exception:
                    # Preserve deterministic fact answer cleanly on adapter errors/mocks
                    pass

            store = KnowledgeStore(
                db_path=self._ctx.knowledge_db,
                index_path=self._ctx.knowledge_db.with_suffix(".faiss"),
            )
            exp = ExplainabilityRecord(
                decision_id=f"ask-{uuid.uuid4().hex[:10]}",
                agent_name="ask_the_run_cli",
                decision="abstain" if abstained else "answered_with_citations",
                why=f"intent={plan.intent}, tools={[t for t, _, _ in tool_outputs]}",
                evidence=[
                    EvidencePointer(source="mcp_record", summary=fact[:200]) for fact in facts[:5]
                ]
                or [EvidencePointer(source="mcp_client", summary="No grounded record found")],
                confidence=0.0 if abstained else (0.95 if citations_valid else 0.5),
                recommendation=(
                    "Collect missing telemetry" if abstained else "Verify cited record IDs"
                ),
                model=model_name,
                prompt_version=prompt_ver,
                tokens_in=tokens_in,
                tokens_out=tokens_out,
                cost_usd=cost_usd,
                latency_ms=latency_ms,
            )
            store.record_decision(exp)
            span.set_attribute("ask.abstained", abstained)
            span.set_attribute("ask.injection_blocked", inj_blocked)

            return AskResult(
                question=question,
                intent=plan.intent,
                tool_calls=[name for name, _ in plan.calls],
                answer=answer,
                cited_record_ids=cited_ids,
                citations_valid=citations_valid,
                abstained=abstained,
                injection_blocked=inj_blocked,
                latency_ms=latency_ms,
                explainability=exp,
            )

    def _extract_facts(
        self,
        intent: str,
        question: str,
        outputs: list[tuple[str, bool, dict[str, Any]]],
    ) -> tuple[list[str], list[str], set[str], bool]:
        """Extract verified factual statements and valid record IDs from MCP outputs."""
        facts: list[str] = []
        cited: list[str] = []
        valid_pool: set[str] = set()
        inj_blocked = False
        q_lower = question.lower()

        for tool_name, ok, payload in outputs:
            if not ok or "error" in payload:
                continue

            if tool_name == "get_failure_analysis":
                fid = str(payload["failure_id"])
                raw_sum = str(payload.get("summary", {}).get("content", ""))
                clean_sum, blocked = _strip_injection_clauses(raw_sum)
                inj_blocked = inj_blocked or blocked
                valid_pool.add(fid)
                cited.append(fid)
                facts.append(
                    f"[{fid}] test={payload['test_id']} category={payload['category']} "
                    f"summary={clean_sum}"
                )

            elif tool_name == "explain_decision":
                did = str(payload["decision_id"])
                raw_why = str(payload.get("why", {}).get("content", ""))
                clean_why, blocked = _strip_injection_clauses(raw_why)
                inj_blocked = inj_blocked or blocked
                valid_pool.add(did)
                cited.append(did)
                facts.append(
                    f"[{did}] agent={payload['agent_name']} decision={payload['decision']} "
                    f"confidence={payload['confidence']} model={payload['model']} why={clean_why}"
                )

            elif tool_name == "heal_locator":
                did_val = str(payload.get("decision_id") or payload.get("original_locator") or "")
                prop = payload.get("proposed_locator")
                if did_val and prop:
                    valid_pool.add(did_val)
                    cited.append(did_val)
                    facts.append(
                        f"[{did_val}] proposed_locator={prop} mode={payload.get('mode')} "
                        f"confidence={payload.get('confidence')}"
                    )

            elif tool_name == "select_tests":
                cid = str(payload["change_id"])
                tests = payload.get("selected_tests", [])
                if tests:
                    valid_pool.add(cid)
                    cited.append(cid)
                    names = ", ".join(str(t["node_id"]) for t in tests[:4])
                    facts.append(
                        f"[{cid}] selected={payload['selected_count']}/{payload['total_tests']} "
                        f"estimated_time_saved={payload['estimated_time_saved_pct']:.1f}% "
                        f"({names})"
                    )

            elif tool_name == "search_similar_failures":
                for match in payload.get("matches", []):
                    fid = str(match["failure_id"])
                    raw_sum = str(match.get("summary", {}).get("content", ""))
                    clean_sum, blocked = _strip_injection_clauses(raw_sum)
                    inj_blocked = inj_blocked or blocked
                    valid_pool.add(fid)
                    cited.append(fid)
                    facts.append(
                        f"[{fid}] test={match['test_id']} category={match['category']} "
                        f"similarity={match['similarity']} summary={clean_sum}"
                    )

            elif tool_name == "get_quality_report" and intent in {
                "quality_metrics",
                "test_selection",
                "similarity_search",
            }:
                runs = payload.get("benchmark_runs", [])
                cat_mix = payload.get("failure_category_mix", {})
                fb = payload.get("feedback_summary", {})
                for run in runs:
                    rid = str(run["run_id"])
                    valid_pool.add(rid)
                # Filter relevant benchmark runs when metrics question asks about specifics
                if runs:
                    for run in runs:
                        rid = str(run["run_id"])
                        bname = str(run["baseline_name"])
                        bname_l = bname.lower()
                        if (
                            ("heal" in q_lower and run["heal_success_rate"] is not None)
                            or ("triage" in q_lower and run["triage_accuracy"] is not None)
                            or ("risk" in q_lower and "risk" in bname_l)
                            or ("flaky" in q_lower and "risk" in bname_l)
                            or ("pass" in q_lower or "quality" in q_lower or "latency" in q_lower)
                        ):
                            cited.append(rid)
                            parts = [f"[{rid}] baseline={bname} provider={run['provider']}"]
                            if run["heal_success_rate"] is not None:
                                parts.append(
                                    f"heal={run['heal_success_rate'] * 100:.1f}% "
                                    f"false_heal={run['false_heal_rate'] * 100:.1f}% "
                                    f"abstention={run['abstention_rate'] * 100:.1f}%"
                                )
                            if run["triage_accuracy"] is not None:
                                f1 = (run["triage_heldout_macro_f1"] or 0.0) * 100.0
                                parts.append(
                                    f"triage_acc={run['triage_accuracy'] * 100:.1f}% "
                                    f"triage_f1={f1:.1f}%"
                                )
                            parts.append(f"avg_latency={run['avg_latency_ms']:.2f}ms")
                            facts.append(" ".join(parts))

                if cat_mix and (
                    "triage" in q_lower or "category" in q_lower or "failure" in q_lower
                ):
                    cat_id = "failures-store"
                    valid_pool.add(cat_id)
                    cited.append(cat_id)
                    facts.append(
                        f"[{cat_id}] failure_count={payload.get('failure_count', 0)} mix={cat_mix}"
                    )

                if ("feedback" in q_lower or "threshold" in q_lower) and fb.get("total_events", 0):
                    audits = fb.get("threshold_audits", [])
                    aid = str(audits[-1]["audit_id"]) if audits else "feedback-store"
                    valid_pool.add(aid)
                    cited.append(aid)
                    facts.append(
                        f"[{aid}] feedback_events={fb['total_events']} audits={len(audits)}"
                    )

                if ("trend" in q_lower or "history" in q_lower) and len(runs) < 2:
                    # Fewer than 2 periods -> cannot report a multi-period trend
                    return [], [], set(), inj_blocked

        dedup_cited = list(dict.fromkeys(cited))
        return facts[:8], dedup_cited[:8], valid_pool, inj_blocked

    def _assemble_answer(
        self,
        question: str,
        facts: list[str],
        cited_ids: list[str],
    ) -> str:
        """Assemble concise deterministic grounded answer referencing every citation."""
        cite_str = ", ".join(f"[{cid}]" for cid in cited_ids)
        joined = " | ".join(facts[:5])
        return f"Evidence ({cite_str}) for {question.strip()!r}: {joined}"
