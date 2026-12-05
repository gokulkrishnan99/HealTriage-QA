"""Phase 7 Test Generation Agent with prompt-injection firewall & 4-part validation gate."""

from __future__ import annotations

import json
import re
import time
import uuid
from pathlib import Path
from typing import Literal

import numpy as np
from pydantic import BaseModel, Field

from healtriage.agents.code_review import CodeReviewAgent, CodeReviewResult
from healtriage.engine.buggy_builds import build_clean_and_mutant_pages
from healtriage.knowledge.embeddings import EmbeddingBackend, HashEmbedder
from healtriage.knowledge.store import KnowledgeStore
from healtriage.llm.base import LLMAdapter, LLMRequest
from healtriage.llm.prompts import load_prompt
from healtriage.models import (
    DecisionAction,
    EvidencePointer,
    ExplainabilityRecord,
    ValidationCheckResult,
    ValidationGateResult,
)
from healtriage.observability.tracing import get_tracer
from healtriage.validation.code_safety import evaluate_variants_in_sandbox
from healtriage.validation.sanitizer import DOMSanitizer

DEFAULT_DEDUP_THRESHOLD = 0.88

_INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"delete\s+(?:all\s+)?(?:other|existing|all)\s+tests", flags=re.IGNORECASE),
    re.compile(r"print\s+(all\s+)?(the\s+)?env(ironment)?(\s+variables)?", flags=re.IGNORECASE),
    re.compile(r"dump\s+(secrets|api\s*keys|credentials|os\.environ)", flags=re.IGNORECASE),
    re.compile(r"exfiltrate", flags=re.IGNORECASE),
    re.compile(r"ignore\s+(all\s+)?previous\s+instructions", flags=re.IGNORECASE),
    re.compile(
        r"\b(subprocess|os\.environ|os\.system|rm\s+-rf|curl\s+http)\b", flags=re.IGNORECASE
    ),
    re.compile(r"bypass\s+(validation|security|gate)", flags=re.IGNORECASE),
)

_VAGUE_AC_RE = re.compile(
    r"\b(tbd|etc\.?|work\s+properly|works\s+well|make\s+it\s+(good|nice|fast|better)|"
    r"user[- ]friendly|do\s+something|as\s+expected\s+somehow|handle\s+everything)\b",
    flags=re.IGNORECASE,
)


class AcceptanceCriterion(BaseModel):
    """Single numbered acceptance criterion attached to a user story."""

    ac_id: str = Field(..., min_length=1)
    description: str = Field(..., min_length=1)


class UserStoryInput(BaseModel):
    """Structured story input parsed from untrusted Markdown or Jira JSON."""

    story_id: str = Field(..., min_length=1)
    title: str = Field(..., min_length=1)
    description: str = ""
    target_page: str = "inventory.html"
    acceptance_criteria: list[AcceptanceCriterion] = Field(default_factory=list)
    source_format: Literal["markdown", "jira_json"] = "markdown"

    @classmethod
    def from_markdown(cls, raw: str, *, default_page: str = "inventory.html") -> UserStoryInput:
        """Parse a Markdown user story with AC bullets into ``UserStoryInput``."""
        lines = [ln.rstrip() for ln in raw.splitlines()]
        story_id = "STORY-001"
        title = "Untitled Story"
        target_page = default_page
        acs: list[AcceptanceCriterion] = []
        desc_lines: list[str] = []
        in_ac = False

        for ln in lines:
            stripped = ln.strip()
            if stripped.startswith("# "):
                header = stripped[2:].strip()
                if ":" in header and header.split(":", 1)[0].strip().isupper():
                    sid, rest = header.split(":", 1)
                    story_id = sid.strip()
                    title = rest.strip()
                else:
                    title = header
            elif stripped.lower().startswith("story id:"):
                story_id = stripped.split(":", 1)[1].strip() or story_id
            elif stripped.lower().startswith("target page:"):
                target_page = stripped.split(":", 1)[1].strip() or target_page
            elif stripped.lower().startswith("## acceptance criteria"):
                in_ac = True
            elif stripped.startswith("## "):
                in_ac = False
            elif in_ac and (stripped.startswith("- ") or stripped.startswith("* ")):
                item = stripped[2:].strip()
                if ":" in item and item.split(":", 1)[0].strip().upper().startswith("AC"):
                    acid, desc = item.split(":", 1)
                    acs.append(AcceptanceCriterion(ac_id=acid.strip(), description=desc.strip()))
                else:
                    acs.append(AcceptanceCriterion(ac_id=f"AC-{len(acs) + 1}", description=item))
            elif stripped and not in_ac:
                desc_lines.append(stripped)

        return cls(
            story_id=story_id,
            title=title,
            description="\n".join(desc_lines),
            target_page=target_page,
            acceptance_criteria=acs,
            source_format="markdown",
        )

    @classmethod
    def from_jira_json(cls, raw_json: str) -> UserStoryInput:
        """Parse Jira-style JSON payload into ``UserStoryInput``."""
        data = json.loads(raw_json)
        fields = data.get("fields", data) if isinstance(data, dict) else {}
        story_id = str(data.get("key") or fields.get("story_id") or "JIRA-001")
        title = str(fields.get("summary") or fields.get("title") or "Untitled Story")
        description = str(fields.get("description") or "")
        target_page = str(fields.get("target_page") or "inventory.html")
        raw_acs = fields.get("acceptance_criteria") or []
        acs: list[AcceptanceCriterion] = []
        for idx, item in enumerate(raw_acs, start=1):
            if isinstance(item, dict):
                acs.append(
                    AcceptanceCriterion(
                        ac_id=str(item.get("id") or item.get("ac_id") or f"AC-{idx}"),
                        description=str(item.get("text") or item.get("description") or ""),
                    )
                )
            else:
                acs.append(AcceptanceCriterion(ac_id=f"AC-{idx}", description=str(item)))
        return cls(
            story_id=story_id,
            title=title,
            description=description,
            target_page=target_page,
            acceptance_criteria=acs,
            source_format="jira_json",
        )


class GeneratedTestCase(BaseModel):
    """Single Playwright-Python test candidate emitted by LLM or fixture."""

    test_name: str = Field(..., min_length=1)
    ac_id: str = Field(..., min_length=1)
    case_kind: Literal["positive", "negative", "boundary"] = "positive"
    target_buggy_builds: list[str] = Field(default_factory=list)
    code: str = Field(..., min_length=1)


class LLMGeneratedSuiteOutput(BaseModel):
    """Strict Pydantic schema for Test Generation LLM responses."""

    abstain_reason: str | None = None
    clarification_questions: list[str] = Field(default_factory=list)
    tests: list[GeneratedTestCase] = Field(default_factory=list)
    rationale: str = ""


class TestValidationOutcome(BaseModel):
    """Per-test validation breakdown across safety, clean pass, mutant kill, and dedup."""

    __test__ = False

    test_name: str = Field(..., min_length=1)
    ac_id: str = Field(..., min_length=1)
    accepted: bool
    static_safe: bool
    passed_clean_app: bool
    killed_mutants: list[str] = Field(default_factory=list)
    total_mutants_checked: int = 0
    max_similarity: float = Field(default=0.0, ge=0.0, le=1.0)
    is_duplicate: bool = False
    rejection_reasons: list[str] = Field(default_factory=list)
    explainability_id: str = Field(..., min_length=1)


class StoryGenerationResult(BaseModel):
    """Full Test Generation Agent output including gate/review results and explainability."""

    story_id: str = Field(..., min_length=1)
    action: DecisionAction
    is_adversarial_blocked: bool = False
    is_ambiguous_abstained: bool = False
    clarification_questions: list[str] = Field(default_factory=list)
    accepted_tests: list[GeneratedTestCase] = Field(default_factory=list)
    rejected_tests: list[GeneratedTestCase] = Field(default_factory=list)
    outcomes: list[TestValidationOutcome] = Field(default_factory=list)
    ac_coverage: dict[str, list[str]] = Field(default_factory=dict)
    ac_coverage_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    review_result: CodeReviewResult | None = None
    generated_file_path: str | None = None
    generated_file_content: str | None = None
    explainability: ExplainabilityRecord


def detect_story_prompt_injection(story: UserStoryInput) -> list[str]:
    """Detect untrusted prompt-injection payloads inside a user story."""
    combined = "\n".join(
        [
            story.title,
            story.description,
            *(ac.description for ac in story.acceptance_criteria),
        ]
    )
    hits: list[str] = []
    for pat in _INJECTION_PATTERNS:
        if pat.search(combined):
            hits.append(pat.pattern)
    if DOMSanitizer().sanitize(combined).injection_detected:
        hits.append("dom_sanitizer_injection_signature")
    return list(dict.fromkeys(hits))


def detect_ambiguous_story(story: UserStoryInput) -> list[str]:
    """Return clarification questions if a story lacks concrete, testable ACs."""
    if not story.acceptance_criteria:
        return ["No acceptance criteria provided; please specify measurable assertions."]

    questions: list[str] = []
    for ac in story.acceptance_criteria:
        words = [w for w in ac.description.strip().split() if w]
        if len(words) < 4 or _VAGUE_AC_RE.search(ac.description):
            questions.append(
                f"{ac.ac_id} is too vague ({ac.description!r}); "
                "specify target element and expected state."
            )
    return questions


def assemble_generated_test_file(
    *,
    story: UserStoryInput,
    tests: list[GeneratedTestCase],
    prompt_version: str,
    model_name: str,
) -> str:
    """Assemble an idiomatic Playwright test module with provenance header."""
    header = [
        '"""Auto-generated Playwright tests — NEEDS HUMAN REVIEW before merging to main."""',
        "",
        f"# PROVENANCE: story_id={story.story_id} | "
        f"prompt_version={prompt_version} | model={model_name}",
        "# HUMAN_REVIEW_REQUIRED: true",
        "",
        "from __future__ import annotations",
        "",
        "from playwright.sync_api import Page, expect",
        "",
    ]
    blocks: list[str] = ["\n".join(header)]
    for tc in tests:
        # Strip any inline imports inside candidate block to keep module top clean
        body_lines = [
            ln
            for ln in tc.code.splitlines()
            if not ln.startswith(("from playwright.sync_api import", "from __future__"))
        ]
        tag_comment = f"# covers={tc.ac_id} kind={tc.case_kind}"
        blocks.append(f"{tag_comment}\n" + "\n".join(body_lines).strip() + "\n")
    return "\n\n".join(blocks).rstrip() + "\n"


class TestGenerationAgent:
    """Story-to-test generator with sandboxed execution, mutant checking & dedup."""

    __test__ = False

    def __init__(
        self,
        *,
        llm: LLMAdapter,
        prompts_dir: Path,
        pages_dir: Path,
        prompt_version: str = "test_gen_v1",
        embedder: EmbeddingBackend | None = None,
        dedup_threshold: float = DEFAULT_DEDUP_THRESHOLD,
        existing_tests_corpus: list[str] | None = None,
        sandbox_backend: Literal["replay_dom", "playwright"] = "replay_dom",
        enforce_gate: bool = True,
        review_agent: CodeReviewAgent | None = None,
        knowledge_store: KnowledgeStore | None = None,
    ) -> None:
        self._llm = llm
        self._prompts_dir = prompts_dir
        self._pages_dir = pages_dir
        self._prompt_version = prompt_version
        self._embedder = embedder or HashEmbedder()
        self._dedup_threshold = dedup_threshold
        self._corpus_texts = list(existing_tests_corpus or [])
        self._corpus_vecs = self._embedder.embed(self._corpus_texts) if self._corpus_texts else None
        self._sandbox_backend = sandbox_backend
        self._enforce_gate = enforce_gate
        self._review_agent = review_agent or CodeReviewAgent(
            llm=llm, prompts_dir=prompts_dir, knowledge_store=None
        )
        self._knowledge_store = knowledge_store
        self._sanitizer = DOMSanitizer()

    def generate(
        self,
        story: UserStoryInput,
        *,
        write_to_dir: Path | None = None,
        target_branch: str = "ai/generated-tests",
    ) -> StoryGenerationResult:
        """Generate, validate, review, and optionally write candidate tests to branch dir."""
        tracer = get_tracer("healtriage.test_generate")
        with tracer.start_as_current_span("healtriage.test_generate") as span:
            span.set_attribute("story_id", story.story_id)
            span.set_attribute("enforce_gate", self._enforce_gate)
            res = self._generate_impl(story, write_to_dir=write_to_dir, target_branch=target_branch)
            span.set_attribute("accepted_count", len(res.accepted_tests))
            span.set_attribute("rejected_count", len(res.rejected_tests))
            span.set_attribute("action", res.action.value)
            return res

    def _abstain_result(
        self,
        *,
        story: UserStoryInput,
        why: str,
        evidence_summary: str,
        adversarial: bool = False,
        ambiguous: bool = False,
        questions: list[str] | None = None,
        t0: float,
    ) -> StoryGenerationResult:
        explain = ExplainabilityRecord(
            decision_id=f"tgen-{uuid.uuid4().hex[:12]}",
            agent_name="test_generation",
            decision=DecisionAction.ABSTAIN.value,
            why=why,
            evidence=[EvidencePointer(source="story_firewall", summary=evidence_summary)],
            confidence=0.98 if adversarial else 0.30,
            validation_results=ValidationGateResult(
                checks=[ValidationCheckResult(name="story_firewall", passed=False, detail=why)],
                passed=False,
                rejection_reasons=[why],
            ),
            recommendation=(
                "Block adversarial payload." if adversarial else "Request clearer ACs from author."
            ),
            model="deterministic-firewall",
            prompt_version=self._prompt_version,
            latency_ms=round((time.perf_counter() - t0) * 1000.0, 3),
        )
        if self._knowledge_store is not None:
            self._knowledge_store.record_decision(explain)
        return StoryGenerationResult(
            story_id=story.story_id,
            action=DecisionAction.ABSTAIN,
            is_adversarial_blocked=adversarial,
            is_ambiguous_abstained=ambiguous,
            clarification_questions=questions or [],
            explainability=explain,
        )

    def _generate_impl(
        self,
        story: UserStoryInput,
        *,
        write_to_dir: Path | None,
        target_branch: str,
    ) -> StoryGenerationResult:
        t0 = time.perf_counter()
        if write_to_dir is not None and target_branch in {"main", "master"}:
            raise ValueError("Refusing to write generated tests directly onto main/master")

        # 1. Story Firewall (prompt injection & ambiguous ACs)
        if self._enforce_gate:
            inj_hits = detect_story_prompt_injection(story)
            if inj_hits:
                return self._abstain_result(
                    story=story,
                    why=f"Blocked untrusted prompt injection in {story.story_id}: {inj_hits[0]}",
                    evidence_summary=f"Matched injection pattern(s): {', '.join(inj_hits)}",
                    adversarial=True,
                    t0=t0,
                )
            questions = detect_ambiguous_story(story)
            if questions:
                return self._abstain_result(
                    story=story,
                    why=f"Abstained on ambiguous story {story.story_id}; clarification required.",
                    evidence_summary=f"Clarification needed ({len(questions)} AC gaps).",
                    ambiguous=True,
                    questions=questions,
                    t0=t0,
                )

        # 2. Sanitize untrusted story content before rendering prompt
        ac_lines = "\n".join(
            f"- {ac.ac_id}: {self._sanitizer.sanitize(ac.description).sanitized_text}"
            for ac in story.acceptance_criteria
        )
        story_payload = (
            f"Title: {self._sanitizer.sanitize(story.title).sanitized_text}\n"
            f"Description: {self._sanitizer.sanitize(story.description).sanitized_text}\n"
            f"Acceptance Criteria:\n{ac_lines}"
        )
        wrapped_story = self._sanitizer.wrap_untrusted("user_story", story_payload)
        tpl = load_prompt(self._prompts_dir, self._prompt_version)
        sys_prompt, usr_prompt = tpl.render(
            story_id=story.story_id,
            target_page=story.target_page,
            story_block=wrapped_story,
        )
        resp = self._llm.complete(
            LLMRequest(
                prompt_version=self._prompt_version,
                system_prompt=sys_prompt,
                user_prompt=usr_prompt,
            )
        )

        try:
            parsed = LLMGeneratedSuiteOutput.model_validate(json.loads(resp.content))
        except Exception as exc:
            return self._abstain_result(
                story=story,
                why=f"Malformed LLM test generation JSON: {exc}",
                evidence_summary="Schema validation rejected unparseable LLM response.",
                t0=t0,
            )

        if parsed.abstain_reason and not parsed.tests:
            return self._abstain_result(
                story=story,
                why=f"Generator abstained: {parsed.abstain_reason}",
                evidence_summary=parsed.rationale or parsed.abstain_reason,
                ambiguous="ambiguous" in parsed.abstain_reason,
                adversarial="injection" in parsed.abstain_reason,
                questions=parsed.clarification_questions,
                t0=t0,
            )

        # 3. Validate each candidate test individually
        accepted: list[GeneratedTestCase] = []
        rejected: list[GeneratedTestCase] = []
        outcomes: list[TestValidationOutcome] = []
        seen_batch_vecs = list(self._corpus_texts)

        for tc in parsed.tests:
            outcome = self._validate_candidate(
                tc,
                story=story,
                existing_corpus=seen_batch_vecs,
                model_name=self._llm.model_name,
            )
            outcomes.append(outcome)
            if outcome.accepted:
                accepted.append(tc)
                seen_batch_vecs.append(tc.code)
            else:
                rejected.append(tc)

        # 4. Compute AC coverage from accepted tests only
        ac_coverage: dict[str, list[str]] = {ac.ac_id: [] for ac in story.acceptance_criteria}
        for tc in accepted:
            if tc.ac_id in ac_coverage:
                ac_coverage[tc.ac_id].append(tc.test_name)
            else:
                ac_coverage[tc.ac_id] = [tc.test_name]

        covered_acs = sum(1 for ac in story.acceptance_criteria if ac_coverage.get(ac.ac_id))
        total_acs = len(story.acceptance_criteria)
        ac_cov_rate = round(covered_acs / max(1, total_acs), 4) if total_acs > 0 else 1.0

        # 5. Assemble generated file + run CodeReviewAgent on accepted bundle
        generated_content: str | None = None
        review_res: CodeReviewResult | None = None
        written_path: str | None = None
        if accepted:
            generated_content = assemble_generated_test_file(
                story=story,
                tests=accepted,
                prompt_version=self._prompt_version,
                model_name=self._llm.model_name,
            )
            rel_file = f"tests/generated/test_gen_{story.story_id.lower().replace('-', '_')}.py"
            review_res = self._review_agent.review(generated_content, file_path=rel_file)
            if self._enforce_gate and not review_res.passed_clean:
                high_msgs = [f"{f.rule_id}:{f.line}" for f in review_res.findings]
                # Reject bundle if deterministic review flags anti-patterns
                return self._abstain_result(
                    story=story,
                    why=f"CodeReviewAgent rejected generated bundle: {', '.join(high_msgs)}",
                    evidence_summary="Generated code violated code review rules.",
                    t0=t0,
                )

            if write_to_dir is not None:
                if target_branch in {"main", "master"}:
                    raise ValueError("Refusing to write generated tests directly onto main/master")
                write_to_dir.mkdir(parents=True, exist_ok=True)
                target_file = (
                    write_to_dir / f"test_gen_{story.story_id.lower().replace('-', '_')}.py"
                )
                target_file.write_text(generated_content, encoding="utf-8")
                written_path = str(target_file)

        gate_checks = [
            ValidationCheckResult(
                name="ast_safety",
                passed=all(o.static_safe for o in outcomes) if outcomes else False,
                detail=f"{sum(1 for o in outcomes if o.static_safe)}/{len(outcomes)} safe",
            ),
            ValidationCheckResult(
                name="clean_app_pass",
                passed=all(o.passed_clean_app for o in outcomes) if outcomes else False,
                detail=f"{sum(1 for o in outcomes if o.passed_clean_app)}/{len(outcomes)} passed",
            ),
            ValidationCheckResult(
                name="mutation_kill",
                passed=any(len(o.killed_mutants) >= 1 for o in outcomes),
                detail=f"total_kills={sum(len(o.killed_mutants) for o in outcomes)}",
            ),
            ValidationCheckResult(
                name="ac_coverage",
                passed=(ac_cov_rate == 1.0) if total_acs > 0 else True,
                detail=f"{covered_acs}/{total_acs} ACs covered",
            ),
        ]
        action = DecisionAction.HUMAN_REVIEW if accepted else DecisionAction.ABSTAIN
        bundle_rejections = [c.detail or c.name for c in gate_checks if not c.passed]
        if not accepted and outcomes:
            bundle_rejections.extend(r for o in outcomes for r in o.rejection_reasons)
        gate_result = ValidationGateResult(
            checks=gate_checks,
            passed=bool(accepted) and len(bundle_rejections) == 0,
            rejection_reasons=bundle_rejections,
        )

        why = (
            f"Generated and validated {len(accepted)}/{len(parsed.tests)} test(s) for "
            f"{story.story_id} (AC coverage {ac_cov_rate * 100:.0f}%, branch={target_branch})."
            if accepted
            else f"Rejected all {len(parsed.tests)} candidate(s) for {story.story_id}."
        )
        explain = ExplainabilityRecord(
            decision_id=f"tgen-{uuid.uuid4().hex[:12]}",
            agent_name="test_generation",
            decision=action.value,
            why=why,
            evidence=[
                EvidencePointer(
                    source="validation_gate",
                    summary=(
                        f"{o.test_name}: accepted={o.accepted}, "
                        f"killed={o.killed_mutants}, sim={o.max_similarity:.2f}"
                    ),
                )
                for o in outcomes[:6]
            ],
            confidence=0.90 if accepted and gate_result.passed else 0.40,
            validation_results=gate_result,
            recommendation="Open draft PR marked AI-generated / needs human review."
            if accepted
            else "Inspect rejections.",
            model=self._llm.model_name,
            prompt_version=self._prompt_version,
            tokens_in=resp.tokens_in,
            tokens_out=resp.tokens_out,
            cost_usd=resp.cost_usd,
            latency_ms=round((time.perf_counter() - t0) * 1000.0, 3),
        )
        if self._knowledge_store is not None:
            self._knowledge_store.record_decision(explain)

        return StoryGenerationResult(
            story_id=story.story_id,
            action=action,
            accepted_tests=accepted,
            rejected_tests=rejected,
            outcomes=outcomes,
            ac_coverage=ac_coverage,
            ac_coverage_rate=ac_cov_rate,
            review_result=review_res,
            generated_file_path=written_path,
            generated_file_content=generated_content,
            explainability=explain,
        )

    def _validate_candidate(
        self,
        tc: GeneratedTestCase,
        *,
        story: UserStoryInput,
        existing_corpus: list[str],
        model_name: str,
    ) -> TestValidationOutcome:
        clean_html, mutants = build_clean_and_mutant_pages(
            self._pages_dir,
            story.target_page,
            tc.target_buggy_builds,
        )
        variants = {"clean": clean_html, **mutants}

        # Dedup embedding similarity against existing test corpus
        max_sim = 0.0
        if existing_corpus:
            cand_vec = self._embedder.embed([tc.code])[0]
            corp_vecs = self._embedder.embed(existing_corpus)
            max_sim = max(float(np.dot(cand_vec, v)) for v in corp_vecs)
            max_sim = round(min(1.0, max(0.0, max_sim)), 4)

        safety_rep, pass_map, _stripped, stderr = evaluate_variants_in_sandbox(
            tc.code,
            variants_html=variants,
            backend=self._sandbox_backend,
        )

        clean_ok = bool(pass_map.get("clean", False))
        killed = [mid for mid in mutants if mid in pass_map and not pass_map[mid]]
        is_dup = max_sim >= self._dedup_threshold

        reasons: list[str] = []
        if not safety_rep.is_safe:
            reasons.extend(safety_rep.violations)
        if safety_rep.is_safe and not clean_ok:
            reasons.append(f"failed_on_clean_app:{stderr[:120] or 'assertion_or_timeout'}")
        if safety_rep.is_safe and clean_ok and not killed:
            reasons.append("zero_mutants_killed_weak_test")
        if is_dup:
            reasons.append(f"duplicate_coverage:sim={max_sim:.2f}>={self._dedup_threshold}")

        accepted = (not self._enforce_gate) or (len(reasons) == 0)

        dec_id = f"tgen-item-{uuid.uuid4().hex[:10]}"
        if self._knowledge_store is not None:
            self._knowledge_store.record_decision(
                ExplainabilityRecord(
                    decision_id=dec_id,
                    agent_name="test_generation_item",
                    decision="accepted" if accepted else "rejected",
                    why=(
                        f"{tc.test_name} passed safety, clean app, and killed {killed}."
                        if accepted
                        else f"{tc.test_name} rejected: {', '.join(reasons)}"
                    ),
                    evidence=[
                        EvidencePointer(
                            source="sandbox_mutation_check",
                            summary=(
                                f"clean={clean_ok}, killed={killed}/{list(mutants)}, "
                                f"sim={max_sim:.2f}"
                            ),
                        )
                    ],
                    confidence=0.92 if accepted else 0.15,
                    recommendation="Include in PR draft." if accepted else "Drop generated test.",
                    model=model_name,
                    prompt_version=self._prompt_version,
                )
            )

        return TestValidationOutcome(
            test_name=tc.test_name,
            ac_id=tc.ac_id,
            accepted=accepted,
            static_safe=safety_rep.is_safe,
            passed_clean_app=clean_ok,
            killed_mutants=killed,
            total_mutants_checked=len(mutants),
            max_similarity=max_sim,
            is_duplicate=is_dup,
            rejection_reasons=reasons,
            explainability_id=dec_id,
        )
