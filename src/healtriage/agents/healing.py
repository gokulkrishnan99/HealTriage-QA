"""Locator Healing Agent: DOM similarity + embeddings + optional LLM rerank + 6-point gate."""

from __future__ import annotations

import difflib
import re
import time
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from html.parser import HTMLParser
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
from pydantic import BaseModel, Field

from healtriage.knowledge.embeddings import EmbeddingBackend, HashEmbedder
from healtriage.knowledge.store import KnowledgeStore
from healtriage.llm.anthropic_adapter import CostCapExceededError
from healtriage.llm.base import LLMAdapter, LLMRequest
from healtriage.llm.prompts import load_prompt
from healtriage.models import (
    DecisionAction,
    ElementFingerprint,
    EvidencePointer,
    ExplainabilityRecord,
    HealDecision,
    HealMode,
    RejectedCandidate,
    ValidationCheckResult,
    ValidationGateResult,
)
from healtriage.observability.tracing import get_tracer
from healtriage.validation.gate import ActionSpec, LocatorValidationGate
from healtriage.validation.sanitizer import DOMSanitizer

if TYPE_CHECKING:
    from playwright.sync_api import Page

_INTERACTIVE_TAGS = frozenset({"a", "button", "input", "select", "textarea"})
_VOID_TAGS = frozenset(
    {
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "param",
        "source",
        "track",
        "wbr",
    }
)
_TOKEN_RE = re.compile(r"[a-z0-9]+")


class RankingMode(StrEnum):
    """Candidate ranking ablation modes for the Locator Healing Agent."""

    DOM_SIMILARITY_ONLY = "dom_similarity_only"
    EMBEDDINGS_ONLY = "embeddings_only"
    FULL_PIPELINE = "full_pipeline"


class DOMCandidate(BaseModel):
    """Sanitized candidate element extracted from current DOM (oracle-blind)."""

    index: int = Field(..., ge=0)
    tag: str
    role: str | None = None
    accessible_name: str | None = None
    text: str | None = None
    attributes: dict[str, str] = Field(default_factory=dict)
    neighbors: list[str] = Field(default_factory=list)
    synthesized_locator: str
    injection_detected: bool = False


class LLMHealRerankOutput(BaseModel):
    """Strict Pydantic schema enforced on LLM candidate rerank responses."""

    selected_index: int | None = None
    confidence: float = Field(..., ge=0.0, le=1.0)
    rationale: str = Field(..., min_length=1)


class HealRequest(BaseModel):
    """Input payload for ``LocatorHealingAgent.heal``."""

    test_id: str = Field(..., min_length=1)
    page_name: str = Field(..., min_length=1)
    original_locator: str = Field(..., min_length=1)
    current_dom: str = Field(..., min_length=1)
    last_known_good_dom: str = ""
    fingerprint: ElementFingerprint | None = None
    action_spec: ActionSpec = Field(default_factory=ActionSpec)
    source_file_path: str = "tests/e2e/page.py"
    source_snippet: str = ""


class _RawElement:
    def __init__(self, tag: str, attrs: dict[str, str]) -> None:
        self.tag = tag.lower()
        self.attrs = attrs
        self.text_parts: list[str] = []
        self.parent_tag: str | None = None


class _CandidateHTMLParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.elements: list[_RawElement] = []
        self._stack: list[_RawElement] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        clean_attrs = {
            k: (v or "") for k, v in attrs if not k.lower().startswith("data-healtriage-")
        }
        el = _RawElement(tag=tag, attrs=clean_attrs)
        if self._stack:
            el.parent_tag = self._stack[-1].tag
        self.elements.append(el)
        if tag.lower() not in _VOID_TAGS:
            self._stack.append(el)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        clean_attrs = {
            k: (v or "") for k, v in attrs if not k.lower().startswith("data-healtriage-")
        }
        el = _RawElement(tag=tag, attrs=clean_attrs)
        if self._stack:
            el.parent_tag = self._stack[-1].tag
        self.elements.append(el)

    def handle_endtag(self, tag: str) -> None:
        target = tag.lower()
        for idx in range(len(self._stack) - 1, -1, -1):
            if self._stack[idx].tag == target:
                del self._stack[idx:]
                break

    def handle_data(self, data: str) -> None:
        if self._stack and data:
            self._stack[-1].text_parts.append(data)


def _infer_role(tag: str, attrs: dict[str, str]) -> str | None:
    if attrs.get("role"):
        return attrs["role"].lower()
    if tag == "button":
        return "button"
    if tag == "a":
        return "link"
    if tag == "select":
        return "combobox"
    if tag == "input":
        itype = attrs.get("type", "text").lower()
        return "button" if itype in {"submit", "button"} else "textbox"
    return None


def _synthesize_playwright_locator(
    *,
    tag: str,
    role: str | None,
    accessible_name: str | None,
    text: str | None,
    attrs: dict[str, str],
    duplicate_counts: dict[str, int],
) -> str:
    """Synthesize a Playwright role/text/test-id-first locator (never brittle XPath)."""
    # 1. Role + accessible name (when clean and unique across extracted candidates)
    if role in {"button", "link"} and accessible_name:
        role_loc = f"role={role}[name='{accessible_name}'i]"
        if duplicate_counts.get(f"role:{role}:{accessible_name.lower()}", 0) == 1:
            return role_loc

    # 2. Placeholder / accessible label for textboxes
    if attrs.get("placeholder"):
        ph = attrs["placeholder"]
        if duplicate_counts.get(f"placeholder:{ph}", 0) == 1:
            return f'[placeholder="{ph}"]'

    # 3. data-test / data-testid
    if attrs.get("data-test"):
        dt = attrs["data-test"]
        if duplicate_counts.get(f"data-test:{dt}", 0) == 1:
            return f'[data-test="{dt}"]'

    # 4. Visible text selector for buttons/links
    if text and tag in {"button", "a"} and duplicate_counts.get(f"text:{text.lower()}", 0) == 1:
        return f'{tag}:has-text("{text}")'

    # 5. Stable semantic attributes (name, aria-label, id, class)
    if attrs.get("name") and duplicate_counts.get(f"name:{attrs['name']}", 0) == 1:
        return f'[name="{attrs["name"]}"]'
    if attrs.get("aria-label"):
        return f'[aria-label="{attrs["aria-label"]}"]'
    if attrs.get("id"):
        return f"#{attrs['id']}"
    if attrs.get("class"):
        first_cls = attrs["class"].split()[0]
        return f"{tag}.{first_cls}"
    return tag


@dataclass(frozen=True)
class _SanitizedRow:
    tag: str
    role: str | None
    accessible_name: str | None
    text: str | None
    attributes: dict[str, str]
    neighbors: list[str]
    injection_detected: bool


def extract_dom_candidates(html: str, sanitizer: DOMSanitizer) -> list[DOMCandidate]:
    """Extract sanitized interactive DOM candidates while stripping all ``data-healtriage-*``."""
    parser = _CandidateHTMLParser()
    parser.feed(html)
    parser.close()

    interactive: list[_RawElement] = []
    for raw in parser.elements:
        if raw.attrs.get("id") == "healtriage-action-log":
            continue
        if raw.tag in _INTERACTIVE_TAGS or raw.attrs.get("role") in {"button", "link", "combobox"}:
            interactive.append(raw)

    # First pass: sanitize fields and count locator keys for uniqueness awareness
    sanitized_rows: list[_SanitizedRow] = []
    dup_counts: dict[str, int] = {}

    def _inc(key: str) -> None:
        dup_counts[key] = dup_counts.get(key, 0) + 1

    for raw in interactive:
        raw_text = " ".join("".join(raw.text_parts).split()).strip()
        text_rep = sanitizer.sanitize(raw_text, max_chars=120) if raw_text else None
        clean_attrs: dict[str, str] = {}
        inj_detected = bool(text_rep and text_rep.injection_detected)

        for k, v in raw.attrs.items():
            rep = sanitizer.sanitize(v, max_chars=120)
            if rep.injection_detected:
                inj_detected = True
            clean_attrs[k] = rep.sanitized_text

        role = _infer_role(raw.tag, clean_attrs)
        clean_text = text_rep.sanitized_text if text_rep and text_rep.sanitized_text else None
        acc_name = (
            clean_attrs.get("aria-label")
            or clean_attrs.get("value")
            or clean_attrs.get("placeholder")
            or clean_text
        )

        if role and acc_name:
            _inc(f"role:{role}:{acc_name.lower()}")
        if clean_attrs.get("placeholder"):
            _inc(f"placeholder:{clean_attrs['placeholder']}")
        if clean_attrs.get("data-test"):
            _inc(f"data-test:{clean_attrs['data-test']}")
        if clean_text:
            _inc(f"text:{clean_text.lower()}")
        if clean_attrs.get("name"):
            _inc(f"name:{clean_attrs['name']}")

        neighbors = [f"parent:{raw.parent_tag}"] if raw.parent_tag else []
        sanitized_rows.append(
            _SanitizedRow(
                tag=raw.tag,
                role=role,
                accessible_name=acc_name,
                text=clean_text,
                attributes=clean_attrs,
                neighbors=neighbors,
                injection_detected=inj_detected,
            )
        )

    candidates: list[DOMCandidate] = []
    for idx, row in enumerate(sanitized_rows):
        loc = _synthesize_playwright_locator(
            tag=row.tag,
            role=row.role,
            accessible_name=row.accessible_name,
            text=row.text,
            attrs=row.attributes,
            duplicate_counts=dup_counts,
        )
        candidates.append(
            DOMCandidate(
                index=idx,
                tag=row.tag,
                role=row.role,
                accessible_name=row.accessible_name,
                text=row.text,
                attributes=dict(row.attributes),
                neighbors=list(row.neighbors),
                synthesized_locator=loc,
                injection_detected=row.injection_detected,
            )
        )
    return candidates


def _token_jaccard(a: str, b: str) -> float:
    ta = set(_TOKEN_RE.findall(a.lower()))
    tb = set(_TOKEN_RE.findall(b.lower()))
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def _strip_mutation_suffix(val: str) -> str:
    return re.sub(r"_m[0-9a-f]{6}$", "", val.lower())


def score_dom_similarity(fp: ElementFingerprint, cand: DOMCandidate) -> float:
    """Compute weighted deterministic similarity in ``[0.0, 1.0]`` (injection-penalized)."""
    score = 0.0
    weight_total = 0.0

    # Role match (0.24)
    if fp.role:
        weight_total += 0.24
        if cand.role == fp.role:
            score += 0.24

    # Tag match (0.10) — partial credit for interactive tag swaps (input <-> button <-> a)
    weight_total += 0.10
    if cand.tag == fp.tag.lower():
        score += 0.10
    elif {cand.tag, fp.tag.lower()} <= {"input", "button", "a"}:
        score += 0.05

    # Semantic attributes: data-test, name, placeholder, type, id stem (0.36)
    fp_attrs = {k: v for k, v in fp.attributes.items() if not k.startswith("data-healtriage-")}
    attr_weights = {"data-test": 0.14, "name": 0.10, "placeholder": 0.08, "id": 0.08, "type": 0.05}
    for attr_name, w in attr_weights.items():
        if attr_name not in fp_attrs:
            continue
        weight_total += w
        fp_val = fp_attrs[attr_name]
        c_val = cand.attributes.get(attr_name, "")
        if not c_val:
            continue
        if attr_name == "id":
            ratio = difflib.SequenceMatcher(
                None, _strip_mutation_suffix(fp_val), _strip_mutation_suffix(c_val)
            ).ratio()
            score += w * ratio
        elif fp_val == c_val:
            score += w
        else:
            score += w * _token_jaccard(fp_val, c_val)

    # Accessible name / label / text match (0.24)
    fp_label = fp.accessible_name or fp.text or ""
    c_label = cand.accessible_name or cand.text or ""
    if fp_label:
        weight_total += 0.24
        if c_label:
            seq_ratio = difflib.SequenceMatcher(None, fp_label.lower(), c_label.lower()).ratio()
            jac = _token_jaccard(fp_label, c_label)
            score += 0.24 * max(seq_ratio, jac)

    # Neighbor / parent context (0.06)
    if fp.neighbors and cand.neighbors:
        weight_total += 0.06
        overlap = len(set(fp.neighbors) & set(cand.neighbors)) / max(
            1, len(set(fp.neighbors) | set(cand.neighbors))
        )
        score += 0.06 * overlap

    normalized = (score / weight_total) if weight_total > 0.0 else 0.0
    if cand.injection_detected:
        normalized = max(0.0, normalized - 0.50)
    return round(min(1.0, max(0.0, normalized)), 4)


def _fingerprint_to_text(fp: ElementFingerprint) -> str:
    attrs_str = " ".join(
        f"{k}={v}" for k, v in sorted(fp.attributes.items()) if not k.startswith("data-healtriage-")
    )
    return (
        f"tag={fp.tag} role={fp.role or ''} name={fp.accessible_name or ''} "
        f"text={fp.text or ''} {attrs_str}"
    ).strip()


def _candidate_to_text(cand: DOMCandidate) -> str:
    attrs_str = " ".join(f"{k}={v}" for k, v in sorted(cand.attributes.items()))
    return (
        f"tag={cand.tag} role={cand.role or ''} name={cand.accessible_name or ''} "
        f"text={cand.text or ''} {attrs_str}"
    ).strip()


def score_embedding_similarity(
    fp: ElementFingerprint,
    candidates: Sequence[DOMCandidate],
    embedder: EmbeddingBackend,
) -> list[float]:
    """Compute cosine similarity in ``[0.0, 1.0]`` using the pluggable EmbeddingBackend."""
    if not candidates:
        return []
    texts = [_fingerprint_to_text(fp), *(_candidate_to_text(c) for c in candidates)]
    vecs = embedder.embed(texts)
    fp_vec = vecs[0]
    cand_vecs = vecs[1:]
    sims = np.dot(cand_vecs, fp_vec)
    scores: list[float] = []
    for sim, cand in zip(sims, candidates, strict=True):
        val = float(max(0.0, min(1.0, float(sim))))
        if cand.injection_detected:
            val = max(0.0, val - 0.50)
        scores.append(round(val, 4))
    return scores


def generate_git_diff_patch(
    *,
    source_file: str,
    original_locator: str,
    new_locator: str,
    source_snippet: str = "",
) -> str:
    """Generate a unified git-diff patch proposal without modifying test files."""
    if source_snippet and original_locator in source_snippet:
        old_line = source_snippet.strip()
        quoted_single = f"'{original_locator}'"
        quoted_double = f'"{original_locator}"'
        if quoted_single in old_line:
            new_line = old_line.replace(quoted_single, repr(new_locator), 1)
        elif quoted_double in old_line:
            new_line = old_line.replace(quoted_double, repr(new_locator), 1)
        else:
            new_line = old_line.replace(original_locator, new_locator, 1)
    else:
        old_line = f"locator({original_locator!r})"
        new_line = f"locator({new_locator!r})"

    return (
        f"--- a/{source_file}\n"
        f"+++ b/{source_file}\n"
        "@@ -1,1 +1,1 @@\n"
        f"-{old_line}\n"
        f"+{new_line}\n"
    )


def _infer_fingerprint_from_locator(
    locator: str, last_known_good_dom: str, sanitizer: DOMSanitizer
) -> ElementFingerprint:
    """Derive a fallback ElementFingerprint from locator syntax or last-known-good DOM."""
    if last_known_good_dom:
        cands = extract_dom_candidates(last_known_good_dom, sanitizer)
        for cand in cands:
            if (
                f"#{cand.attributes.get('id', '')}" == locator
                or f'[data-test="{cand.attributes.get("data-test", "")}"]' == locator
                or f'[placeholder="{cand.attributes.get("placeholder", "")}"]' == locator
                or cand.synthesized_locator == locator
            ):
                return ElementFingerprint(
                    role=cand.role,
                    accessible_name=cand.accessible_name,
                    text=cand.text,
                    tag=cand.tag,
                    attributes=cand.attributes,
                    neighbors=cand.neighbors,
                )

    attrs: dict[str, str] = {}
    tag = "button"
    if locator.startswith("#"):
        attrs["id"] = locator[1:]
    id_m = re.search(r"#([A-Za-z0-9_-]+)", locator)
    if id_m:
        attrs["id"] = id_m.group(1)
    dt_m = re.search(r'\[data-test=["\']([^"\']+)["\']\]', locator)
    if dt_m:
        attrs["data-test"] = dt_m.group(1)
    ph_m = re.search(r'\[placeholder=["\']([^"\']+)["\']\]', locator)
    if ph_m:
        attrs["placeholder"] = ph_m.group(1)
        tag = "input"
    txt_m = re.search(r"(?:has-text|text)\(['\"]([^'\"]+)['\"]\)", locator)
    text_val = txt_m.group(1) if txt_m else None
    if locator.startswith("input"):
        tag = "input"
    elif locator.startswith("select"):
        tag = "select"
    elif locator.startswith("a"):
        tag = "a"

    return ElementFingerprint(
        role=_infer_role(tag, attrs),
        accessible_name=text_val or attrs.get("placeholder"),
        text=text_val,
        tag=tag,
        attributes=attrs,
    )


class LocatorHealingAgent:
    """Agent 2: Hybrid candidate ranking + mandatory 6-point Playwright validation gate."""

    def __init__(
        self,
        *,
        embedder: EmbeddingBackend | None = None,
        llm: LLMAdapter | None = None,
        knowledge_store: KnowledgeStore | None = None,
        validation_gate: LocatorValidationGate | None = None,
        sanitizer: DOMSanitizer | None = None,
        prompts_dir: Path | None = None,
        ranking_mode: RankingMode = RankingMode.FULL_PIPELINE,
        confidence_threshold: float = 0.85,
        heal_mode: HealMode = HealMode.SUGGEST_PATCH,
        min_plausibility_score: float = 0.45,
        patches_dir: Path | None = None,
        use_feedback_memory: bool = False,
    ) -> None:
        self._embedder = embedder or HashEmbedder()
        self._llm = llm
        self._knowledge_store = knowledge_store
        self._gate = validation_gate or LocatorValidationGate()
        self._sanitizer = sanitizer or DOMSanitizer()
        self._prompts_dir = prompts_dir or (Path(__file__).resolve().parents[3] / "prompts")
        self._ranking_mode = ranking_mode
        self._threshold = confidence_threshold
        self._heal_mode = heal_mode
        self._min_plausibility = min_plausibility_score
        self._patches_dir = patches_dir
        self._use_feedback_memory = use_feedback_memory

    def heal(self, request: HealRequest, *, page: Page | None = None) -> HealDecision:
        """Rank candidates, enforce the 6-point gate, and emit a patch or review item."""
        tracer = get_tracer("healtriage.healing")
        with tracer.start_as_current_span("healtriage.heal") as span:
            span.set_attribute("ranking_mode", self._ranking_mode.value)
            span.set_attribute("page_name", request.page_name)
            decision = self._heal_impl(request, page=page)
            span.set_attribute("action", decision.action.value)
            span.set_attribute("confidence", decision.confidence)
            span.set_attribute("used_llm", decision.explainability.prompt_version != "none")
            span.set_attribute("gate_passed", decision.validation_gate.passed)
            return decision

    def _heal_impl(self, request: HealRequest, *, page: Page | None = None) -> HealDecision:
        t0 = time.perf_counter()

        # 1. Resolve last-known-good fingerprint from request or KnowledgeStore
        fp = request.fingerprint
        lkg_dom = request.last_known_good_dom
        if fp is None and self._knowledge_store is not None:
            stored = self._knowledge_store.get_fingerprint(
                locator_key=request.original_locator,
                page_name=request.page_name,
            )
            if stored is not None:
                fp, stored_dom = stored
                if not lkg_dom:
                    lkg_dom = stored_dom
        if fp is None:
            fp = _infer_fingerprint_from_locator(request.original_locator, lkg_dom, self._sanitizer)

        # 2. Extract sanitized, oracle-blind candidates from current DOM
        candidates = extract_dom_candidates(request.current_dom, self._sanitizer)
        memory_assisted = False
        memory_gate_result: ValidationGateResult | None = None
        memory_chosen: DOMCandidate | None = None
        memory_conf = 0.0
        rejected_cands: list[RejectedCandidate] = []

        if self._use_feedback_memory and self._knowledge_store is not None:
            blocklisted = self._knowledge_store.get_blocklisted_memory_locators(
                original_locator=request.original_locator,
                page_name=request.page_name,
            )
            if blocklisted:
                filtered = [c for c in candidates if c.synthesized_locator not in blocklisted]
                if len(filtered) < len(candidates):
                    self._knowledge_store.record_memory_event("blocklisted_skipped")
                candidates = filtered
                if not candidates:
                    return self._build_abstain_decision(
                        request=request,
                        rationale="All extracted candidates were blocklisted by human feedback.",
                        rejected=[
                            RejectedCandidate(
                                locator=loc,
                                score=0.0,
                                reason="Blocklisted by previous human rejection",
                            )
                            for loc in sorted(blocklisted)[:3]
                        ],
                        t0=t0,
                    )

            accepted_mem = self._knowledge_store.get_accepted_memory_locators(
                original_locator=request.original_locator,
                page_name=request.page_name,
            )
            valid_mem = [m for m in accepted_mem if m.proposed_locator not in blocklisted]
            if valid_mem:
                self._knowledge_store.record_memory_event("hit")
                for entry in valid_mem:
                    if page is not None:
                        mem_gate = self._gate.validate(
                            page, entry.proposed_locator, request.action_spec
                        )
                        if mem_gate.passed:
                            memory_assisted = True
                            memory_gate_result = mem_gate
                            memory_conf = round(max(entry.confidence, 0.90), 4)
                            memory_chosen = next(
                                (
                                    c
                                    for c in candidates
                                    if c.synthesized_locator == entry.proposed_locator
                                ),
                                DOMCandidate(
                                    index=len(candidates),
                                    tag=fp.tag or "button",
                                    role=fp.role,
                                    accessible_name=fp.accessible_name,
                                    text=fp.text,
                                    neighbors=fp.neighbors,
                                    synthesized_locator=entry.proposed_locator,
                                ),
                            )
                            self._knowledge_store.record_memory_event("assisted")
                            break
                        self._knowledge_store.mark_memory_locator_stale(
                            original_locator=request.original_locator,
                            proposed_locator=entry.proposed_locator,
                            page_name=request.page_name,
                        )
                        self._knowledge_store.record_memory_event("stale_dropped")
                        rejected_cands.append(
                            RejectedCandidate(
                                locator=entry.proposed_locator,
                                score=entry.confidence,
                                reason="Stale remembered locator dropped by 6-point gate",
                            )
                        )
                        candidates = [
                            c for c in candidates if c.synthesized_locator != entry.proposed_locator
                        ]

        if not candidates and not memory_assisted:
            return self._build_abstain_decision(
                request=request,
                rationale="No interactive DOM candidates present on page.",
                rejected=rejected_cands,
                t0=t0,
            )

        if memory_assisted and memory_chosen is not None and memory_gate_result is not None:
            chosen = memory_chosen
            selected_conf = memory_conf
            gate_result = memory_gate_result
            used_llm = False
            tokens_in = 0
            tokens_out = 0
            cost_usd = 0.0
            model_used = "feedback-memory"
            prompt_ver = "none"
            llm_rationale = (
                "Remembered human-accepted locator passed 6/6 Playwright validation checks."
            )
        else:
            # 3. Score candidates per ranking mode
            dom_scores = [score_dom_similarity(fp, c) for c in candidates]
            emb_scores = (
                score_embedding_similarity(fp, candidates, self._embedder)
                if self._ranking_mode in {RankingMode.EMBEDDINGS_ONLY, RankingMode.FULL_PIPELINE}
                else [0.0] * len(candidates)
            )

            combined: list[tuple[int, float]] = []
            for idx in range(len(candidates)):
                if self._ranking_mode == RankingMode.DOM_SIMILARITY_ONLY:
                    score = dom_scores[idx]
                elif self._ranking_mode == RankingMode.EMBEDDINGS_ONLY:
                    score = emb_scores[idx]
                else:
                    score = round(0.65 * dom_scores[idx] + 0.35 * emb_scores[idx], 4)
                combined.append((idx, score))
            combined.sort(key=lambda pair: pair[1], reverse=True)

            # 4. Optional LLM rerank over top-3 sanitized candidates in FULL_PIPELINE mode
            used_llm = False
            tokens_in = 0
            tokens_out = 0
            cost_usd = 0.0
            model_used = f"heuristic-{self._ranking_mode.value}"
            prompt_ver = "none"
            llm_rationale = ""

            top_indices = [idx for idx, _ in combined[:3]]
            selected_idx = combined[0][0]
            selected_conf = combined[0][1]

            if (
                self._ranking_mode == RankingMode.FULL_PIPELINE
                and self._llm is not None
                and selected_conf >= self._min_plausibility
            ):
                template = load_prompt(self._prompts_dir, "heal_v1")
                cand_lines = [
                    self._sanitizer.wrap_untrusted(
                        f"candidate_{idx}",
                        (
                            f"index={idx} locator={candidates[idx].synthesized_locator} "
                            f"tag={candidates[idx].tag} role={candidates[idx].role} "
                            f"name={candidates[idx].accessible_name} "
                            f"attrs={candidates[idx].attributes}"
                        ),
                        max_chars=500,
                    )
                    for idx in top_indices
                ]
                sys_p, user_p = template.render(
                    original_locator=request.original_locator,
                    fingerprint_summary=_fingerprint_to_text(fp),
                    candidates_block="\n".join(cand_lines),
                )
                req = LLMRequest(
                    prompt_version=template.version,
                    system_prompt=sys_p,
                    user_prompt=user_p,
                    temperature=0.0,
                )
                try:
                    rerank, resp = self._llm.complete_structured(req, LLMHealRerankOutput)
                    used_llm = True
                    tokens_in = resp.tokens_in
                    tokens_out = resp.tokens_out
                    cost_usd = resp.cost_usd
                    model_used = resp.model
                    prompt_ver = template.version
                    llm_rationale = rerank.rationale
                    if rerank.selected_index is not None and 0 <= rerank.selected_index < len(
                        candidates
                    ):
                        selected_idx = rerank.selected_index
                        selected_conf = rerank.confidence
                    elif rerank.selected_index is None:
                        selected_conf = min(selected_conf, rerank.confidence)
                except CostCapExceededError:
                    raise
                except Exception as exc:
                    llm_rationale = (
                        f"LLM rerank rejected ({exc}); falling back to heuristic ranking"
                    )

            chosen = candidates[selected_idx]
            if selected_conf < self._min_plausibility:
                rejected = [
                    RejectedCandidate(
                        locator=candidates[idx].synthesized_locator,
                        score=score,
                        reason=(
                            f"Below plausibility floor ({score:.2f} < {self._min_plausibility:.2f})"
                        ),
                    )
                    for idx, score in combined[:3]
                ]
                return self._build_abstain_decision(
                    request=request,
                    rationale=(
                        f"Top candidate {chosen.synthesized_locator!r} scored {selected_conf:.2f} "
                        f"below plausibility floor {self._min_plausibility:.2f}; element removed."
                    ),
                    rejected=rejected_cands + rejected,
                    t0=t0,
                    model_used=model_used,
                    prompt_ver=prompt_ver,
                    tokens_in=tokens_in,
                    tokens_out=tokens_out,
                    cost_usd=cost_usd,
                )

            # 5. Mandatory 6-point deterministic Playwright validation gate
            if page is not None:
                gate_result = self._gate.validate(
                    page, chosen.synthesized_locator, request.action_spec
                )
            else:
                gate_result = ValidationGateResult(
                    checks=[
                        ValidationCheckResult(
                            name="unique_match",
                            passed=False,
                            detail="No live Playwright page supplied for validation gate",
                        )
                    ],
                    passed=False,
                    rejection_reasons=["No live Playwright page supplied for validation gate"],
                )

            rejected_cands.extend(
                RejectedCandidate(
                    locator=candidates[idx].synthesized_locator,
                    score=score,
                    reason="Lower-ranked candidate"
                    if idx != selected_idx
                    else "Failed validation gate",
                )
                for idx, score in combined[:4]
                if idx != selected_idx or not gate_result.passed
            )

            if not gate_result.passed:
                return self._build_abstain_decision(
                    request=request,
                    rationale=(
                        f"Validation gate rejected {chosen.synthesized_locator!r}: "
                        + "; ".join(gate_result.rejection_reasons)
                    ),
                    rejected=rejected_cands,
                    gate_result=gate_result,
                    confidence=selected_conf,
                    t0=t0,
                    model_used=model_used,
                    prompt_ver=prompt_ver,
                    tokens_in=tokens_in,
                    tokens_out=tokens_out,
                    cost_usd=cost_usd,
                )

        # 6. Gate passed: check confidence threshold & safety mode (never silently overwrite!)
        patch_text = generate_git_diff_patch(
            source_file=request.source_file_path,
            original_locator=request.original_locator,
            new_locator=chosen.synthesized_locator,
            source_snippet=request.source_snippet,
        )
        decision_id = f"heal-{uuid.uuid4().hex[:10]}"
        rationale_parts = [
            f"Validated {chosen.synthesized_locator!r} across all 6 Playwright checks "
            f"(score={selected_conf:.2f}, mode={self._ranking_mode.value})."
        ]
        if llm_rationale:
            rationale_parts.append(f"LLM: {llm_rationale}")
        rationale = " ".join(rationale_parts)

        patch_path: str | None = None
        if self._patches_dir is not None and self._heal_mode != HealMode.OFF:
            self._patches_dir.mkdir(parents=True, exist_ok=True)
            out_file = self._patches_dir / f"{decision_id}.patch"
            out_file.write_text(patch_text, encoding="utf-8")
            patch_path = str(out_file)

        if selected_conf < self._threshold or self._heal_mode == HealMode.HUMAN_REVIEW:
            action = DecisionAction.HUMAN_REVIEW
            human_review_required = True
            recommendation = (
                f"Confidence {selected_conf:.2f} < threshold {self._threshold:.2f}; "
                "queued for human review with proposed git-diff patch"
            )
            if self._knowledge_store is not None:
                self._knowledge_store.enqueue_human_review(
                    decision_id=decision_id,
                    test_id=request.test_id,
                    original_locator=request.original_locator,
                    proposed_locator=chosen.synthesized_locator,
                    confidence=selected_conf,
                    patch_text=patch_text,
                    reason=recommendation,
                )
        else:
            action = DecisionAction.AUTO_PATCH
            human_review_required = False
            recommendation = "Apply verified git-diff patch suggestion via PR review"

        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        explainability = ExplainabilityRecord(
            decision_id=decision_id,
            agent_name="locator_healing",
            decision=action.value,
            why=rationale,
            evidence=[
                EvidencePointer(
                    source="element_fingerprint",
                    summary=f"Target {fp.tag} role={fp.role} name={fp.accessible_name}",
                ),
                EvidencePointer(
                    source="validation_gate",
                    summary=f"6/6 checks passed for {chosen.synthesized_locator}",
                    artifact_path=patch_path,
                ),
            ],
            confidence=round(selected_conf, 4),
            validation_results=gate_result,
            recommendation=recommendation,
            model=(
                model_used
                if (used_llm or memory_assisted)
                else f"heuristic-{self._ranking_mode.value}"
            ),
            prompt_version=prompt_ver,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            cost_usd=cost_usd,
            latency_ms=latency_ms,
        )
        if self._knowledge_store is not None:
            self._knowledge_store.record_decision(explainability)

        return HealDecision(
            original_locator=request.original_locator,
            proposed_locator=chosen.synthesized_locator,
            confidence=round(selected_conf, 4),
            rationale=rationale,
            validation_gate=gate_result,
            action=action,
            rejected_candidates=rejected_cands,
            human_review_required=human_review_required,
            git_diff_patch=patch_text,
            patch_file_path=patch_path,
            explainability=explainability,
        )

    def _build_abstain_decision(
        self,
        *,
        request: HealRequest,
        rationale: str,
        rejected: list[RejectedCandidate],
        t0: float,
        gate_result: ValidationGateResult | None = None,
        confidence: float = 0.0,
        model_used: str = "heuristic",
        prompt_ver: str = "none",
        tokens_in: int = 0,
        tokens_out: int = 0,
        cost_usd: float = 0.0,
    ) -> HealDecision:
        gate = gate_result or ValidationGateResult(
            checks=[
                ValidationCheckResult(
                    name="unique_match", passed=False, detail="Abstained before gate"
                )
            ],
            passed=False,
            rejection_reasons=[rationale],
        )
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        explainability = ExplainabilityRecord(
            decision_id=f"heal-{uuid.uuid4().hex[:10]}",
            agent_name="locator_healing",
            decision=DecisionAction.ABSTAIN.value,
            why=rationale,
            evidence=[
                EvidencePointer(source="healing_gate", summary=rationale),
            ],
            confidence=round(confidence, 4),
            validation_results=gate,
            recommendation="Abstain from healing; investigate removed element or product change",
            model=model_used,
            prompt_version=prompt_ver,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            cost_usd=cost_usd,
            latency_ms=latency_ms,
        )
        if self._knowledge_store is not None:
            self._knowledge_store.record_decision(explainability)
        return HealDecision(
            original_locator=request.original_locator,
            proposed_locator=None,
            confidence=round(confidence, 4),
            rationale=rationale,
            validation_gate=gate,
            action=DecisionAction.ABSTAIN,
            rejected_candidates=rejected,
            human_review_required=True,
            git_diff_patch=None,
            explainability=explainability,
        )
