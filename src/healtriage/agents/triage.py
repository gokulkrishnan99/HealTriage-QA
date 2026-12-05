"""Rules-first Failure Triage Agent with FAISS recall, event plugin, and LLM fallback."""

from __future__ import annotations

import hashlib
import re
import time
import uuid
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from healtriage.agents.event_plugin import (
    EventEvidence,
    EventEvidenceProvider,
    EventEvidenceStatus,
)
from healtriage.engine.artifacts import NetworkFailureRecord
from healtriage.knowledge.store import KnowledgeStore
from healtriage.llm.anthropic_adapter import CostCapExceededError
from healtriage.llm.base import LLMAdapter, LLMRequest
from healtriage.llm.prompts import load_prompt
from healtriage.models import (
    EvidencePointer,
    ExplainabilityRecord,
    FailureCategory,
    TriageResult,
)
from healtriage.observability.tracing import get_tracer
from healtriage.validation.sanitizer import DOMSanitizer, PIIRedactor


class TriageInput(BaseModel):
    """Normalized failure evidence fed into ``FailureTriageAgent``."""

    test_id: str = Field(..., min_length=1)
    stacktrace: str = ""
    console_errors: list[str] = Field(default_factory=list)
    network_failures: list[NetworkFailureRecord] = Field(default_factory=list)
    dom_snapshot: str = ""
    trace_summary: str = ""
    screenshot_path: str | None = None
    trace_path: str | None = None
    dom_snapshot_path: str | None = None
    retry_outcomes: list[bool] = Field(default_factory=list)
    event_evidence: list[EventEvidence] = Field(default_factory=list)
    correlation_id: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class LLMTriageOutput(BaseModel):
    """Strict Pydantic schema enforced on LLM triage responses."""

    category: FailureCategory
    confidence: float = Field(..., ge=0.0, le=1.0)
    rationale: str = Field(..., min_length=1)
    recommended_action: str = Field(..., min_length=1)


class RuleEvaluation(BaseModel):
    """Intermediate output from deterministic rules before optional LLM routing."""

    category: FailureCategory | None = None
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    ambiguous: bool = True
    reason: str = ""
    recommended_action: str = ""
    scores: dict[str, float] = Field(default_factory=dict)
    evidence: list[EvidencePointer] = Field(default_factory=list)


_ACTION_BY_CATEGORY: dict[FailureCategory, str] = {
    FailureCategory.LOCATOR: "Invoke Locator Healing Agent with captured ElementFingerprint",
    FailureCategory.BACKEND: "Escalate backend/API or async event failure to service owner",
    FailureCategory.ENVIRONMENT: "Verify test environment health, DNS/ports, and runner config",
    FailureCategory.DATA: "Check test credentials, seeded fixture records, and account state",
    FailureCategory.ASSERTION: "Review test assertion expectation and stale test data",
    FailureCategory.PRODUCT_DEFECT: "File product bug with attached HAR, screenshot, and trace",
    FailureCategory.FLAKY: (
        "Quarantine flaky test and replace brittle waits with web-first assertions"
    ),
}

_ENV_PATTERNS = re.compile(
    r"(?i)(ERR_NAME_NOT_RESOLVED|ERR_CONNECTION_REFUSED|ECONNREFUSED|ENOTFOUND|"
    r"TargetClosedError|browser has been closed|executable doesn't exist|"
    r"DNS_PROBE|certificate has expired|502 Bad Gateway.*nginx)"
)
_LOCATOR_PATTERNS = re.compile(
    r"(?i)(waiting for locator\(|locator\.|strict mode violation|resolved to \d+ elements|"
    r"Element is not attached to the DOM|selector\s+['\"][^'\"]+['\"]\s+not found)"
)
_DATA_PATTERNS = re.compile(
    r"(?i)(locked out|Epic sadface: Sorry, this user|invalid credentials|"
    r"Username and password do not match|seed data missing|account suspended|"
    r"401 Unauthorized|403 Forbidden)"
)
_ASSERTION_PATTERNS = re.compile(
    r"(?i)(AssertionError|assert\s+.+\s*==|Expected:\s*.+\s*Received:|"
    r"to_have_text|to_contain_text|expect\(.+\)\.to_)"
)
_BACKEND_STACK_PATTERNS = re.compile(
    r"(?i)(500 Internal Server Error|503 Service Unavailable|504 Gateway Timeout|"
    r"upstream timed out|dead-letter|kafka broker unavailable)"
)


class RulesTriageClassifier:
    """Deterministic, rules-first triage classifier using only verifiable failure signals."""

    def __init__(self, *, confidence_threshold: float = 0.75) -> None:
        self._threshold = confidence_threshold

    def evaluate(
        self,
        failure: TriageInput,
        *,
        sanitized_dom: str,
        sanitized_stack: str,
        sanitized_console: list[str],
        sanitized_trace: str,
        events: list[EventEvidence],
    ) -> RuleEvaluation:
        """Score deterministic signals across all 7 categories and detect ambiguity."""
        scores: dict[FailureCategory, float] = {cat: 0.0 for cat in FailureCategory}
        evidence: list[EvidencePointer] = []

        # 1. Retry history -> flaky signal (e.g., failed once then passed on retry)
        if (
            failure.retry_outcomes
            and False in failure.retry_outcomes
            and True in failure.retry_outcomes
        ):
            scores[FailureCategory.FLAKY] += 0.88
            evidence.append(
                EvidencePointer(
                    source="retry_history",
                    summary=f"Mixed retry outcomes observed: {failure.retry_outcomes}",
                    artifact_path=failure.trace_path,
                )
            )

        # 2. Async event-evidence plugin (missing / late / error order.confirmed)
        for ev in events:
            if ev.status in {
                EventEvidenceStatus.MISSING,
                EventEvidenceStatus.LATE,
                EventEvidenceStatus.ERROR,
            }:
                scores[FailureCategory.BACKEND] += 0.86
                sim_prefix = "[SIMULATED] " if ev.is_simulated else ""
                evidence.append(
                    EvidencePointer(
                        source=f"event:{ev.topic}",
                        summary=(
                            f"{sim_prefix}Event {ev.topic} status={ev.status.value} "
                            f"for correlation_id={ev.correlation_id}: {ev.detail}"
                        ),
                    )
                )

        # 3. Network HAR / HTTP failures
        server_errors = [
            nf for nf in failure.network_failures if nf.status is not None and nf.status >= 500
        ]
        auth_errors = [nf for nf in failure.network_failures if nf.status in {401, 403}]
        transport_errors = [
            nf for nf in failure.network_failures if nf.status is None and nf.failure_text
        ]
        if server_errors:
            scores[FailureCategory.BACKEND] += 0.90
            sample = server_errors[0]
            evidence.append(
                EvidencePointer(
                    source="har",
                    summary=f"HTTP {sample.status} on {sample.method} {sample.url}",
                )
            )
        if auth_errors:
            scores[FailureCategory.DATA] += 0.82
            sample = auth_errors[0]
            evidence.append(
                EvidencePointer(
                    source="har",
                    summary=f"HTTP {sample.status} auth/credential rejection on {sample.url}",
                )
            )
        if transport_errors:
            joined_net = " ".join(t.failure_text or "" for t in transport_errors)
            if _ENV_PATTERNS.search(joined_net):
                scores[FailureCategory.ENVIRONMENT] += 0.90
            else:
                scores[FailureCategory.BACKEND] += 0.60
            evidence.append(
                EvidencePointer(
                    source="network",
                    summary=f"Request failed: {transport_errors[0].failure_text}",
                )
            )

        # 4. Environment & crash signals (stacktrace + console + trace)
        combined_non_dom = "\n".join([sanitized_stack, *sanitized_console, sanitized_trace])
        if _ENV_PATTERNS.search(combined_non_dom):
            scores[FailureCategory.ENVIRONMENT] += 0.88
            evidence.append(
                EvidencePointer(
                    source="stacktrace",
                    summary="Environment/DNS/browser process error detected",
                    artifact_path=failure.trace_path,
                )
            )

        # 5. Test data / credential signals (stacktrace + sanitized DOM)
        combined_all = combined_non_dom + "\n" + sanitized_dom
        if _DATA_PATTERNS.search(combined_all):
            scores[FailureCategory.DATA] += 0.84
            evidence.append(
                EvidencePointer(
                    source="dom_or_stacktrace",
                    summary="Account lockout, credential mismatch, or missing test data signal",
                    artifact_path=failure.dom_snapshot_path,
                )
            )

        # 6. Backend clues in console/stacktrace
        if _BACKEND_STACK_PATTERNS.search(combined_non_dom):
            scores[FailureCategory.BACKEND] += 0.82
            evidence.append(
                EvidencePointer(
                    source="console",
                    summary="Server/API 5xx error text reported in console or stacktrace",
                )
            )

        # 7. Locator drift signals (Playwright locator timeout with healthy network)
        if _LOCATOR_PATTERNS.search(sanitized_stack) and not server_errors:
            scores[FailureCategory.LOCATOR] += 0.85
            evidence.append(
                EvidencePointer(
                    source="stacktrace",
                    summary=(
                        "Playwright locator wait/strict-mode failure with no 5xx network errors"
                    ),
                    artifact_path=failure.dom_snapshot_path,
                )
            )

        # 8. Assertion signals (weaker on their own because AssertionError can mask product_defect)
        if _ASSERTION_PATTERNS.search(sanitized_stack) and not _LOCATOR_PATTERNS.search(
            sanitized_stack
        ):
            # Business calculation mismatches vs. test assertion bugs keep lower confidence
            # so ambiguous assertion failures route cleanly to LLM disambiguation.
            scores[FailureCategory.ASSERTION] += 0.62
            evidence.append(
                EvidencePointer(
                    source="stacktrace",
                    summary="Assertion failure observed in test expectation",
                    artifact_path=failure.screenshot_path,
                )
            )

        ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
        top_cat, top_score = ranked[0]
        second_cat, second_score = ranked[1]

        normalized_scores = {
            cat.value: round(min(1.0, val), 4) for cat, val in scores.items() if val > 0.0
        }
        capped_top = min(0.98, top_score)

        # Ambiguity conditions: no strong rule fired OR two categories conflict closely
        conflict = second_score > 0.0 and (top_score - second_score) < 0.15
        ambiguous = top_score < self._threshold or conflict

        if top_score == 0.0:
            return RuleEvaluation(
                category=None,
                confidence=0.0,
                ambiguous=True,
                reason="No deterministic rule fired; case requires LLM or abstention.",
                recommended_action="Route to LLM classifier for ambiguous evidence",
                scores=normalized_scores,
                evidence=evidence,
            )

        if conflict:
            reason = (
                f"Conflicting signals between {top_cat.value} ({top_score:.2f}) "
                f"and {second_cat.value} ({second_score:.2f})"
            )
        elif ambiguous:
            reason = (
                f"Low deterministic confidence for {top_cat.value} ({capped_top:.2f} < "
                f"threshold {self._threshold:.2f})"
            )
        else:
            reason = f"Deterministic rules matched {top_cat.value} (score={capped_top:.2f})"

        return RuleEvaluation(
            category=top_cat,
            confidence=round(capped_top, 4),
            ambiguous=ambiguous,
            reason=reason,
            recommended_action=_ACTION_BY_CATEGORY[top_cat],
            scores=normalized_scores,
            evidence=evidence,
        )


class FailureTriageAgent:
    """Agent 1: Rules-first failure triage with FAISS recall, event plugin, and LLM fallback."""

    def __init__(
        self,
        *,
        llm: LLMAdapter | None = None,
        knowledge_store: KnowledgeStore | None = None,
        event_provider: EventEvidenceProvider | None = None,
        redactor: PIIRedactor | None = None,
        sanitizer: DOMSanitizer | None = None,
        prompts_dir: Path | None = None,
        rules_only: bool = False,
        rule_confidence_threshold: float = 0.75,
        prompt_version: str = "triage_v1",
    ) -> None:
        self._llm = llm
        self._knowledge_store = knowledge_store
        self._event_provider = event_provider
        self._redactor = redactor or PIIRedactor()
        self._sanitizer = sanitizer or DOMSanitizer(redactor=self._redactor)
        self._prompts_dir = prompts_dir or (Path(__file__).resolve().parents[3] / "prompts")
        self._rules_only = rules_only
        self._classifier = RulesTriageClassifier(confidence_threshold=rule_confidence_threshold)
        self._prompt_version = prompt_version

    def triage(self, failure: TriageInput) -> TriageResult:
        """Classify a failure bundle, attach evidence + ExplainabilityRecord, and persist."""
        tracer = get_tracer("healtriage.triage")
        test_hash = hashlib.sha256(failure.test_id.encode("utf-8")).hexdigest()[:12]
        with tracer.start_as_current_span("healtriage.triage") as span:
            span.set_attribute("test_id_hash", test_hash)
            span.set_attribute("rules_only", self._rules_only)
            result = self._triage_impl(failure)
            span.set_attribute("used_llm", result.used_llm)
            span.set_attribute("category", result.category.value)
            span.set_attribute("confidence", result.confidence)
            return result

    def _triage_impl(self, failure: TriageInput) -> TriageResult:
        t0 = time.perf_counter()

        # 1. Sanitize and redact all untrusted artifacts
        stack_rep = self._sanitizer.sanitize(failure.stacktrace, max_chars=2000)
        dom_rep = self._sanitizer.sanitize(failure.dom_snapshot, max_chars=2500)
        trace_rep = self._sanitizer.sanitize(failure.trace_summary, max_chars=1500)
        console_clean = [
            self._sanitizer.sanitize(line, max_chars=400).sanitized_text
            for line in failure.console_errors
        ]

        # 2. Resolve optional event-evidence plugin records
        events = list(failure.event_evidence)
        if not events and self._event_provider is not None and failure.correlation_id:
            events = self._event_provider.lookup(failure.correlation_id)

        # 3. Run deterministic rules-first classifier
        rule_eval = self._classifier.evaluate(
            failure,
            sanitized_dom=dom_rep.sanitized_text,
            sanitized_stack=stack_rep.sanitized_text,
            sanitized_console=console_clean,
            sanitized_trace=trace_rep.sanitized_text,
            events=events,
        )

        # 4. Retrieve similar historical failures from SQLite + FAISS
        query_summary = (
            f"{stack_rep.sanitized_text}\n{' '.join(console_clean)}\n{trace_rep.sanitized_text}"
        ).strip() or failure.test_id
        similar_matches = (
            self._knowledge_store.search_similar(query_summary, top_k=3, min_similarity=0.10)
            if self._knowledge_store is not None
            else []
        )
        similar_ids = [m.failure_id for m in similar_matches]

        # 5. Route ambiguous cases to LLM unless rules_only=True
        used_llm = False
        tokens_in = 0
        tokens_out = 0
        cost_usd = 0.0
        model_used = "rules-only-v1"
        prompt_ver = "rules_only"

        final_category = rule_eval.category or FailureCategory.ASSERTION
        final_confidence = rule_eval.confidence if rule_eval.category is not None else 0.35
        final_why = rule_eval.reason
        final_action = rule_eval.recommended_action or _ACTION_BY_CATEGORY[final_category]

        if rule_eval.ambiguous and not self._rules_only and self._llm is not None:
            template = load_prompt(self._prompts_dir, self._prompt_version)
            artifacts_parts = [
                self._sanitizer.wrap_untrusted("stacktrace", failure.stacktrace, max_chars=1600),
                self._sanitizer.wrap_untrusted(
                    "console", "\n".join(failure.console_errors), max_chars=800
                ),
                self._sanitizer.wrap_untrusted(
                    "network",
                    "\n".join(
                        f"{nf.method} {nf.url} status={nf.status} err={nf.failure_text}"
                        for nf in failure.network_failures
                    ),
                    max_chars=800,
                ),
                self._sanitizer.wrap_untrusted("dom", failure.dom_snapshot, max_chars=1600),
                self._sanitizer.wrap_untrusted("trace", failure.trace_summary, max_chars=1000),
            ]
            if events:
                artifacts_parts.append(
                    self._sanitizer.wrap_untrusted(
                        "event_evidence",
                        "\n".join(
                            f"{e.topic} status={e.status.value} sim={e.is_simulated} {e.detail}"
                            for e in events
                        ),
                        max_chars=600,
                    )
                )

            sys_prompt, user_prompt = template.render(
                test_id=failure.test_id,
                rule_hints=f"{rule_eval.reason} | scores={rule_eval.scores}",
                similar_failures=", ".join(
                    f"{m.failure_id}({m.category.value}:{m.similarity:.2f})"
                    for m in similar_matches
                )
                or "none",
                artifacts_block="\n".join(artifacts_parts),
            )
            req = LLMRequest(
                prompt_version=template.version,
                system_prompt=sys_prompt,
                user_prompt=user_prompt,
                temperature=0.0,
            )
            try:
                llm_out, llm_resp = self._llm.complete_structured(req, LLMTriageOutput)
                used_llm = True
                tokens_in = llm_resp.tokens_in
                tokens_out = llm_resp.tokens_out
                cost_usd = llm_resp.cost_usd
                model_used = llm_resp.model
                prompt_ver = template.version
                final_category = llm_out.category
                final_confidence = llm_out.confidence
                final_why = f"{rule_eval.reason}; LLM resolution: {llm_out.rationale}"
                final_action = llm_out.recommended_action
            except CostCapExceededError:
                raise
            except Exception as exc:
                final_why = (
                    f"{rule_eval.reason}; LLM fallback rejected ({exc}); abstaining/defaulting"
                )
                final_confidence = min(final_confidence, 0.45)

        if any(rep.injection_detected for rep in (stack_rep, dom_rep, trace_rep)):
            rule_eval.evidence.append(
                EvidencePointer(
                    source="security_sanitizer",
                    summary=(
                        "Prompt-injection directive detected and neutralized in untrusted artifact"
                    ),
                )
            )

        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        explainability = ExplainabilityRecord(
            decision_id=f"triage-{uuid.uuid4().hex[:10]}",
            agent_name="failure_triage",
            decision=final_category.value,
            why=final_why,
            evidence=rule_eval.evidence,
            confidence=round(final_confidence, 4),
            recommendation=final_action,
            model=model_used,
            prompt_version=prompt_ver,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            cost_usd=cost_usd,
            latency_ms=latency_ms,
        )

        if self._knowledge_store is not None:
            self._knowledge_store.record_decision(explainability)

        return TriageResult(
            category=final_category,
            confidence=round(final_confidence, 4),
            used_llm=used_llm,
            evidence=rule_eval.evidence,
            recommended_action=final_action,
            similar_failure_ids=similar_ids,
            explainability=explainability,
        )
