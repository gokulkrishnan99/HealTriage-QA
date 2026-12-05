"""Deterministic-first Code Review Agent for Playwright-Python tests (Phase 7).

Rules ``HEALTRIAGE-R001``..``HEALTRIAGE-R006`` run deterministically via AST/regex analysis;
optional LLM invocation only handles ambiguous remainder snippets and human phrasing.
"""

from __future__ import annotations

import ast
import hashlib
import re
import time
import uuid
from enum import StrEnum
from pathlib import Path

from pydantic import BaseModel, Field

from healtriage.knowledge.store import KnowledgeStore
from healtriage.llm.base import LLMAdapter, LLMRequest
from healtriage.llm.prompts import load_prompt
from healtriage.models import EvidencePointer, ExplainabilityRecord
from healtriage.observability.tracing import get_tracer
from healtriage.validation.code_safety import _is_constant_expr, _is_meaningful_expect_call
from healtriage.validation.sanitizer import DOMSanitizer


class ReviewSeverity(StrEnum):
    """Structured severity levels for code review findings."""

    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    INFO = "info"


class ReviewFinding(BaseModel):
    """Single structured finding emitted by CodeReviewAgent."""

    file: str = Field(..., min_length=1)
    line: int = Field(..., ge=1)
    rule_id: str = Field(..., min_length=1)
    severity: ReviewSeverity
    message: str = Field(..., min_length=1)
    suggested_fix: str = Field(..., min_length=1)
    source: str = "deterministic"


class LLMReviewFindingItem(BaseModel):
    """Single ambiguous/phrased finding returned by structured LLM output."""

    line: int = Field(default=1, ge=1)
    rule_id: str = "HEALTRIAGE-R000"
    severity: ReviewSeverity = ReviewSeverity.INFO
    message: str = Field(..., min_length=1)
    suggested_fix: str = Field(..., min_length=1)


class LLMCodeReviewOutput(BaseModel):
    """Strict Pydantic schema for LLM code review assistance."""

    ambiguous_findings: list[LLMReviewFindingItem] = Field(default_factory=list)
    summary: str = Field(..., min_length=1)


class CodeReviewResult(BaseModel):
    """Aggregated code review report with ExplainabilityRecord."""

    file: str = Field(..., min_length=1)
    findings: list[ReviewFinding] = Field(default_factory=list)
    used_llm: bool = False
    passed_clean: bool = False
    explainability: ExplainabilityRecord


_CREDENTIAL_VAR_RE = re.compile(
    r"(password|passwd|secret|api_key|apikey|auth_token|token|private_key)",
    flags=re.IGNORECASE,
)
_KNOWN_TOKEN_RE = re.compile(r"(sk-ant-[a-zA-Z0-9_-]{8,}|ghp_[a-zA-Z0-9]{12,}|AKIA[0-9A-Z]{12,})")
_URL_RE = re.compile(r"https?://[^\s'\"<>]+", flags=re.IGNORECASE)
_SAFE_URL_PREFIXES = (
    "https://www.saucedemo.com",
    "http://www.saucedemo.com",
    "https://saucedemo.com",
    "http://127.0.0.1",
    "http://localhost",
    "https://localhost",
)
_BRITTLE_XPATH_RE = re.compile(r"^(xpath=|\(?//|/\*)")
_AMBIGUOUS_HINT_RE = re.compile(r"#\s*(TODO|FIXME|HACK|AMBIGUOUS|REVIEW)\b", flags=re.IGNORECASE)


def _normalize_stmt_dump(node: ast.stmt) -> str:
    """Serialize an AST statement ignoring source line/column metadata."""
    return ast.dump(node, include_attributes=False)


def _is_brittle_selector(text: str) -> bool:
    s = text.strip()
    if not s or "://" in s:
        return False
    if _BRITTLE_XPATH_RE.match(s):
        return True
    if ":nth-child" in s or ":nth-of-type" in s:
        return True
    if s.count(">") >= 3:
        return True
    # Long space-separated CSS ancestor chains (>= 4 segments) without role/data-test
    parts = [p for p in s.split() if p != ">"]
    return (
        len(parts) >= 4
        and not s.startswith(("[data-test", "button", "text="))
        and any("div" in p or "span" in p for p in parts)
    )


def run_deterministic_review_rules(
    code: str, *, file_path: str = "snippet.py"
) -> list[ReviewFinding]:
    """Run deterministic AST/regex rules ``HEALTRIAGE-R001``..``HEALTRIAGE-R006``."""
    findings: list[ReviewFinding] = []
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        return [
            ReviewFinding(
                file=file_path,
                line=max(1, exc.lineno or 1),
                rule_id="HEALTRIAGE-SYNTAX",
                severity=ReviewSeverity.HIGH,
                message=f"Python syntax error: {exc.msg}",
                suggested_fix="Fix syntax error before submitting PR.",
            )
        ]

    seen_keys: set[tuple[int, str]] = set()

    def add_finding(
        line: int,
        rule_id: str,
        severity: ReviewSeverity,
        message: str,
        fix: str,
    ) -> None:
        key = (max(1, line), rule_id)
        if key in seen_keys:
            return
        seen_keys.add(key)
        findings.append(
            ReviewFinding(
                file=file_path,
                line=max(1, line),
                rule_id=rule_id,
                severity=severity,
                message=message,
                suggested_fix=fix,
                source="deterministic",
            )
        )

    # Walk AST for R001 (sleeps), R003 (brittle selectors), R004 (secrets/URLs), R005 (bare except)
    for node in ast.walk(tree):
        # HEALTRIAGE-R001: Fixed sleeps
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Attribute) and func.attr in {"sleep", "wait_for_timeout"}:
                if func.attr == "wait_for_timeout":
                    add_finding(
                        node.lineno,
                        "HEALTRIAGE-R001",
                        ReviewSeverity.HIGH,
                        "Fixed delay via Playwright wait_for_timeout() introduces flakiness.",
                        "Replace wait_for_timeout() with expect(locator).to_be_visible().",
                    )
                elif isinstance(func.value, ast.Name) and func.value.id in {"time", "asyncio"}:
                    add_finding(
                        node.lineno,
                        "HEALTRIAGE-R001",
                        ReviewSeverity.HIGH,
                        f"Fixed sleep via {func.value.id}.sleep() causes slow/flaky tests.",
                        "Use Playwright web-first assertions instead of fixed sleep().",
                    )
            # HEALTRIAGE-R003: Brittle selector arguments passed to locator/query methods
            if isinstance(func, ast.Attribute) and func.attr in {
                "locator",
                "query_selector",
                "query_selector_all",
                "wait_for_selector",
            }:
                for arg in node.args:
                    if (
                        isinstance(arg, ast.Constant)
                        and isinstance(arg.value, str)
                        and _is_brittle_selector(arg.value)
                    ):
                        add_finding(
                            arg.lineno,
                            "HEALTRIAGE-R003",
                            ReviewSeverity.MEDIUM,
                            f"Brittle selector {arg.value!r} breaks easily on DOM moves.",
                            "Prefer get_by_role(), get_by_placeholder(), or [data-test='...'].",
                        )
            elif isinstance(func, ast.Name) and func.id == "sleep":
                add_finding(
                    node.lineno,
                    "HEALTRIAGE-R001",
                    ReviewSeverity.HIGH,
                    "Direct fixed sleep() call causes flaky timing dependencies.",
                    "Replace sleep() with event/DOM auto-waiting via expect().",
                )

        # HEALTRIAGE-R004: Hardcoded credentials or external non-target URLs
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if (
                    isinstance(target, ast.Name)
                    and _CREDENTIAL_VAR_RE.search(target.id)
                    and isinstance(node.value, ast.Constant)
                    and isinstance(node.value.value, str)
                ):
                    val = node.value.value.strip()
                    if val and not val.startswith("<") and len(val) >= 5:
                        add_finding(
                            node.lineno,
                            "HEALTRIAGE-R004",
                            ReviewSeverity.HIGH,
                            f"Hardcoded credential/secret assigned to {target.id}.",
                            f"Read {target.id} from environment or secret fixture via os.getenv().",
                        )

        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            text_val = node.value
            if _KNOWN_TOKEN_RE.search(text_val):
                add_finding(
                    node.lineno,
                    "HEALTRIAGE-R004",
                    ReviewSeverity.HIGH,
                    "Hardcoded API/SCM token pattern detected in source literal.",
                    "Remove the secret token immediately and inject via environment variables.",
                )
            for url_hit in _URL_RE.findall(text_val):
                if not url_hit.startswith(_SAFE_URL_PREFIXES):
                    add_finding(
                        node.lineno,
                        "HEALTRIAGE-R004",
                        ReviewSeverity.MEDIUM,
                        f"Hardcoded non-target URL {url_hit!r} detected in test code.",
                        "Load target base_url from AppProfile configuration instead of hardcoding.",
                    )

        # HEALTRIAGE-R005: Bare except or silent except Exception: pass
        if isinstance(node, ast.ExceptHandler):
            if node.type is None:
                add_finding(
                    node.lineno,
                    "HEALTRIAGE-R005",
                    ReviewSeverity.MEDIUM,
                    "Bare `except:` swallows KeyboardInterrupt and masks real test failures.",
                    "Catch the specific exception type or let pytest fail cleanly.",
                )
            elif len(node.body) == 1 and isinstance(node.body[0], ast.Pass):
                add_finding(
                    node.lineno,
                    "HEALTRIAGE-R005",
                    ReviewSeverity.MEDIUM,
                    "Silent `except ...: pass` suppresses unexpected test/browser errors.",
                    "Remove the silent handler or re-raise/assert the expected failure condition.",
                )

    # HEALTRIAGE-R002 & HEALTRIAGE-R006 across top-level / class test_* functions
    test_funcs: list[ast.FunctionDef] = [
        n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")
    ]
    seen_body_signatures: dict[str, tuple[str, int]] = {}
    for fn in test_funcs:
        meaningful_asserts = 0
        vacuous_line: int | None = None
        for inner in ast.walk(fn):
            if isinstance(inner, ast.Assert):
                if _is_constant_expr(inner.test):
                    if vacuous_line is None:
                        vacuous_line = inner.lineno
                else:
                    meaningful_asserts += 1
            elif isinstance(inner, ast.Call) and _is_meaningful_expect_call(inner):
                meaningful_asserts += 1

        if meaningful_asserts == 0:
            add_finding(
                vacuous_line or fn.lineno,
                "HEALTRIAGE-R002",
                ReviewSeverity.HIGH,
                f"Test `{fn.name}` has missing or vacuous assertions (never catches regressions).",
                "Add web-first expect(locator).to_be_visible()/to_have_text() or concrete assert.",
            )

        # Normalize statements (ignore leading docstring) to catch duplicate tests
        body_stmts = list(fn.body)
        if (
            body_stmts
            and isinstance(body_stmts[0], ast.Expr)
            and isinstance(body_stmts[0].value, ast.Constant)
            and isinstance(body_stmts[0].value.value, str)
        ):
            body_stmts = body_stmts[1:]
        if len(body_stmts) >= 2:
            sig = hashlib.sha256(
                "|".join(_normalize_stmt_dump(st) for st in body_stmts).encode("utf-8")
            ).hexdigest()
            if sig in seen_body_signatures:
                orig_name, _orig_line = seen_body_signatures[sig]
                add_finding(
                    fn.lineno,
                    "HEALTRIAGE-R006",
                    ReviewSeverity.LOW,
                    f"Test `{fn.name}` duplicates `{orig_name}` AST logic.",
                    "Parameterize tests or extract a shared Page Object helper.",
                )
            else:
                seen_body_signatures[sig] = (fn.name, fn.lineno)

    findings.sort(key=lambda f: (f.line, f.rule_id))
    return findings


class CodeReviewAgent:
    """Deterministic-first test code review agent with optional LLM assistance."""

    def __init__(
        self,
        *,
        llm: LLMAdapter | None = None,
        prompts_dir: Path | None = None,
        prompt_version: str = "code_review_v1",
        knowledge_store: KnowledgeStore | None = None,
        sanitizer: DOMSanitizer | None = None,
    ) -> None:
        self._llm = llm
        self._prompts_dir = prompts_dir
        self._prompt_version = prompt_version
        self._knowledge_store = knowledge_store
        self._sanitizer = sanitizer or DOMSanitizer()

    def review(
        self,
        code: str,
        *,
        file_path: str = "tests/generated/test_candidate.py",
    ) -> CodeReviewResult:
        """Analyze ``code`` deterministically first and run LLM on ambiguous cases."""
        tracer = get_tracer("healtriage.code_review")
        with tracer.start_as_current_span("healtriage.code_review") as span:
            span.set_attribute("rule_engine", "ast_regex_v1")
            res = self._review_impl(code, file_path=file_path)
            span.set_attribute("finding_count", len(res.findings))
            span.set_attribute("used_llm", res.used_llm)
            span.set_attribute("passed_clean", res.passed_clean)
            return res

    def _review_impl(self, code: str, *, file_path: str) -> CodeReviewResult:
        t0 = time.perf_counter()
        findings = run_deterministic_review_rules(code, file_path=file_path)

        used_llm = False
        model_name = "deterministic-rules-only"
        tokens_in = 0
        tokens_out = 0
        cost_usd = 0.0
        max_line = max(1, len(code.splitlines()))

        is_ambiguous = len(findings) == 0 and bool(_AMBIGUOUS_HINT_RE.search(code))
        if is_ambiguous and self._llm is not None and self._prompts_dir is not None:
            tpl = load_prompt(self._prompts_dir, self._prompt_version)
            wrapped_code = self._sanitizer.wrap_untrusted("code_snippet", code)
            sys_prompt, usr_prompt = tpl.render(
                file_path=file_path,
                rule_count=str(len(findings)),
                code_block=wrapped_code,
            )
            parsed, resp = self._llm.complete_structured(
                LLMRequest(
                    prompt_version=self._prompt_version,
                    system_prompt=sys_prompt,
                    user_prompt=usr_prompt,
                ),
                LLMCodeReviewOutput,
            )
            used_llm = True
            model_name = self._llm.model_name
            tokens_in = resp.tokens_in
            tokens_out = resp.tokens_out
            cost_usd = resp.cost_usd
            for item in parsed.ambiguous_findings:
                bounded_line = min(max(1, item.line), max_line)
                findings.append(
                    ReviewFinding(
                        file=file_path,
                        line=bounded_line,
                        rule_id=item.rule_id,
                        severity=item.severity,
                        message=item.message,
                        suggested_fix=item.suggested_fix,
                        source="llm",
                    )
                )

        passed_clean = len(findings) == 0
        rule_ids = sorted({f.rule_id for f in findings})
        why = (
            "No anti-patterns detected across deterministic rules R001-R006."
            if passed_clean
            else f"Flagged {len(findings)} issue(s) across rules {', '.join(rule_ids)}."
        )
        evidence = [
            EvidencePointer(
                source="ast_review_rule",
                summary=f"{f.rule_id} line {f.line} ({f.severity.value}): {f.message}",
            )
            for f in findings[:6]
        ]
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        explain = ExplainabilityRecord(
            decision_id=f"review-{uuid.uuid4().hex[:12]}",
            agent_name="code_review",
            decision="clean" if passed_clean else "changes_requested",
            why=why,
            evidence=evidence,
            confidence=0.95 if not used_llm else 0.80,
            recommendation="Approve test snippet." if passed_clean else "Apply suggested fixes.",
            model=model_name,
            prompt_version=self._prompt_version,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            cost_usd=cost_usd,
            latency_ms=latency_ms,
        )
        if self._knowledge_store is not None:
            self._knowledge_store.record_decision(explain)

        return CodeReviewResult(
            file=file_path,
            findings=findings,
            used_llm=used_llm,
            passed_clean=passed_clean,
            explainability=explain,
        )
