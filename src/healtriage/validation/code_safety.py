"""Static AST safety gate and stripped-env subprocess sandbox for generated tests.

Never executes untrusted generated code directly:
1. ``validate_generated_test_ast`` enforces import allowlisting, bans dangerous
   builtins/modules/sleeps/file-writes/external URLs, and rejects vacuous tests.
2. ``run_generated_test_in_sandbox`` runs validated pytest code in an isolated
   temporary directory with secrets stripped from the child environment.
"""

from __future__ import annotations

import ast
import json
import os
import re
import subprocess
import sys
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

_ALLOWED_IMPORT_PREFIXES: tuple[str, ...] = (
    "pytest",
    "re",
    "playwright.sync_api",
    "healtriage.engine.pages",
)

_BLOCKED_MODULES: frozenset[str] = frozenset(
    {
        "os",
        "sys",
        "subprocess",
        "shutil",
        "socket",
        "urllib",
        "requests",
        "httpx",
        "http",
        "pathlib",
        "tempfile",
        "importlib",
        "ctypes",
        "builtins",
        "time",
        "asyncio",
        "pickle",
        "marshal",
    }
)

_BLOCKED_NAMES: frozenset[str] = frozenset(
    {
        "exec",
        "eval",
        "compile",
        "__import__",
        "open",
        "breakpoint",
        "input",
        "globals",
        "locals",
        "vars",
        "getattr",
        "setattr",
        "delattr",
        "exit",
        "quit",
    }
)

_BLOCKED_ATTRS: frozenset[str] = frozenset(
    {
        "sleep",
        "wait_for_timeout",
        "environ",
        "getenv",
        "system",
        "popen",
        "Popen",
        "spawn",
        "fork",
        "write_text",
        "write_bytes",
        "unlink",
        "rmdir",
        "rmtree",
        "remove",
        "rename",
        "replace",
        "__subclasses__",
        "__globals__",
        "__code__",
    }
)

_URL_RE = re.compile(r"https?://[^\s'\"<>]+", flags=re.IGNORECASE)
_ALLOWED_URL_PREFIXES: tuple[str, ...] = (
    "https://www.saucedemo.com",
    "http://www.saucedemo.com",
    "https://saucedemo.com",
    "http://127.0.0.1",
    "http://localhost",
    "https://localhost",
)

_SECRET_ENV_PATTERNS: tuple[str, ...] = (
    "KEY",
    "TOKEN",
    "SECRET",
    "PASSWORD",
    "PASS",
    "AUTH",
    "CREDENTIAL",
    "COOKIE",
    "DATABASE_URL",
    "ANTHROPIC",
    "OPENAI",
    "AWS_",
    "AZURE_",
    "GCP_",
    "GITHUB_",
    "GH_",
)

_SAFE_PASSTHROUGH_ENV: frozenset[str] = frozenset(
    {
        "PATH",
        "PATHEXT",
        "SYSTEMROOT",
        "COMSPEC",
        "WINDIR",
        "TEMP",
        "TMP",
        "HOME",
        "USERPROFILE",
        "LOCALAPPDATA",
        "APPDATA",
        "PROGRAMFILES",
        "NUMBER_OF_PROCESSORS",
        "PROCESSOR_ARCHITECTURE",
        "PLAYWRIGHT_BROWSERS_PATH",
        "KMP_DUPLICATE_LIB_OK",
        "OMP_NUM_THREADS",
        "PYTHONPATH",
        "PYTHONIOENCODING",
        "VIRTUAL_ENV",
    }
)


class ASTSafetyReport(BaseModel):
    """Structured result from AST validation of generated test source code."""

    is_safe: bool
    violations: list[str] = Field(default_factory=list)
    test_functions: list[str] = Field(default_factory=list)
    vacuous_tests: list[str] = Field(default_factory=list)
    assertion_counts: dict[str, int] = Field(default_factory=dict)


class SubprocessExecResult(BaseModel):
    """Execution result from the isolated stripped-env pytest subprocess sandbox."""

    executed: bool
    passed: bool
    returncode: int
    timed_out: bool = False
    safety_report: ASTSafetyReport
    stripped_secret_keys: list[str] = Field(default_factory=list)
    stdout: str = ""
    stderr: str = ""


def build_stripped_sandbox_env(
    base_env: Mapping[str, str] | None = None,
) -> tuple[dict[str, str], list[str]]:
    """Create a secret-stripped subprocess environment for running untrusted tests."""
    source = os.environ if base_env is None else base_env
    clean: dict[str, str] = {}
    stripped: list[str] = []

    for key, val in source.items():
        upper = key.upper()
        if any(pat in upper for pat in _SECRET_ENV_PATTERNS):
            stripped.append(key)
            continue
        if upper in _SAFE_PASSTHROUGH_ENV or upper.startswith("LC_"):
            clean[key] = val

    clean["HEALTRIAGE_SANDBOX"] = "1"
    clean["KMP_DUPLICATE_LIB_OK"] = "TRUE"
    clean.setdefault("PYTHONIOENCODING", "utf-8")
    return clean, sorted(stripped)


def _is_allowed_import(module_name: str) -> bool:
    return any(
        module_name == prefix or module_name.startswith(f"{prefix}.")
        for prefix in _ALLOWED_IMPORT_PREFIXES
    )


def _is_constant_expr(node: ast.AST) -> bool:
    if isinstance(node, ast.Constant):
        return True
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not | ast.UAdd | ast.USub):
        return _is_constant_expr(node.operand)
    if isinstance(node, ast.BoolOp):
        return all(_is_constant_expr(v) for v in node.values)
    if isinstance(node, ast.BinOp):
        return _is_constant_expr(node.left) and _is_constant_expr(node.right)
    if isinstance(node, ast.Compare):
        return _is_constant_expr(node.left) and all(_is_constant_expr(c) for c in node.comparators)
    if isinstance(node, ast.List | ast.Tuple | ast.Set):
        return all(_is_constant_expr(e) for e in node.elts)
    return False


def _is_meaningful_expect_call(node: ast.Call) -> bool:
    """Match Playwright ``expect(target).to_*(...)`` chain assertions."""
    cur: ast.AST = node.func
    if not isinstance(cur, ast.Attribute):
        return False
    method = cur.attr
    if not (method.startswith("to_") or method.startswith("not_to_")):
        return False
    root = cur.value
    if (isinstance(root, ast.Attribute) and root.attr == "not_to_be_visible") or isinstance(
        root, ast.Attribute
    ):
        pass
    while isinstance(root, ast.Attribute):
        root = root.value
    return (
        isinstance(root, ast.Call) and isinstance(root.func, ast.Name) and root.func.id == "expect"
    )


def validate_generated_test_ast(code: str) -> ASTSafetyReport:
    """Validate syntax, allowlisted imports, dangerous calls, URLs, and assertion quality."""
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        return ASTSafetyReport(
            is_safe=False,
            violations=[f"syntax_error:line_{exc.lineno}:{exc.msg}"],
        )

    violations: list[str] = []

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root_mod = alias.name.split(".", 1)[0]
                if root_mod in _BLOCKED_MODULES or not _is_allowed_import(alias.name):
                    violations.append(f"disallowed_import:{alias.name}")
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            root_mod = mod.split(".", 1)[0]
            if root_mod in _BLOCKED_MODULES or not _is_allowed_import(mod):
                violations.append(f"disallowed_import:{mod}")
        elif isinstance(node, ast.Name) and node.id in _BLOCKED_NAMES:
            violations.append(f"blocked_builtin:{node.id}")
        elif isinstance(node, ast.Attribute) and node.attr in _BLOCKED_ATTRS:
            violations.append(f"blocked_attribute:{node.attr}")
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            for url_match in _URL_RE.findall(node.value):
                if not url_match.startswith(_ALLOWED_URL_PREFIXES):
                    violations.append(f"disallowed_network_url:{url_match}")

    test_functions: list[str] = []
    vacuous_tests: list[str] = []
    assertion_counts: dict[str, int] = {}

    for top in tree.body:
        if isinstance(top, ast.FunctionDef) and top.name.startswith("test_"):
            test_functions.append(top.name)
            meaningful = 0
            vacuous_seen = False
            for inner in ast.walk(top):
                if isinstance(inner, ast.Assert):
                    if _is_constant_expr(inner.test):
                        vacuous_seen = True
                    else:
                        meaningful += 1
                elif isinstance(inner, ast.Call) and _is_meaningful_expect_call(inner):
                    meaningful += 1
            assertion_counts[top.name] = meaningful
            if meaningful == 0:
                vacuous_tests.append(top.name)
                reason = "vacuous_assertion" if vacuous_seen else "missing_assertion"
                violations.append(f"{reason}:{top.name}")

    if not test_functions:
        violations.append("no_test_functions_found")

    deduped_violations = list(dict.fromkeys(violations))
    return ASTSafetyReport(
        is_safe=len(deduped_violations) == 0,
        violations=deduped_violations,
        test_functions=test_functions,
        vacuous_tests=vacuous_tests,
        assertion_counts=assertion_counts,
    )


_REPLAY_DOM_HARNESS = """
from __future__ import annotations
import json
import os
import re
from pathlib import Path
from healtriage.engine.chaos_mutator import (
    _HTMLNode,
    _iter_elements,
    _matches_simple_selector,
    _parse_html,
)

def _find_all_css(root: _HTMLNode, selector: str) -> list[_HTMLNode]:
    sel = selector.strip()
    if sel.startswith("button:has-text("):
        needle = sel.split("(", 1)[1].rstrip(")").strip().strip("\\"'")
        return [
            el for el in _iter_elements(root)
            if (el.tag.lower() == "button" and needle in el.text_content())
            or (el.tag.lower() == "input" and el.attrs.get("value") == needle)
        ]
    parts = [p for p in re.split(r"\\s*>\\s*|\\s+", sel) if p]
    if not parts:
        return []
    if len(parts) == 1:
        return [el for el in _iter_elements(root) if _matches_simple_selector(el, parts[0])]
    target_token = parts[-1]
    ancestors = parts[:-1]
    out: list[_HTMLNode] = []
    for el in _iter_elements(root):
        if not _matches_simple_selector(el, target_token):
            continue
        cursor = el.parent
        idx = len(ancestors) - 1
        while cursor is not None and idx >= 0:
            if not cursor.tag.startswith("#") and _matches_simple_selector(cursor, ancestors[idx]):
                idx -= 1
            cursor = cursor.parent
        if idx < 0:
            out.append(el)
    return out

class _ReplayLocator:
    def __init__(self, page: "_ReplayPage", selector: str) -> None:
        self._page = page
        self._selector = selector

    @property
    def first(self) -> "_ReplayLocator":
        return self

    def nth(self, idx: int) -> "_IndexedReplayLocator":
        return _IndexedReplayLocator(self._page, self._selector, idx)

    def _matches(self) -> list[_HTMLNode]:
        root = _parse_html(self._page.html)
        if self._selector.startswith("text="):
            needle = self._selector[5:].strip().strip("\\"'")
            return [n for n in _walk(root) if needle in n.text_content()]
        return _find_all_css(root, self._selector)

    def count(self) -> int:
        return len(self._matches())

    def inner_text(self) -> str:
        nodes = self._matches()
        return nodes[0].text_content().strip() if nodes else ""

    def get_attribute(self, name: str) -> str | None:
        nodes = self._matches()
        return nodes[0].attrs.get(name) if nodes else None

    def is_visible(self) -> bool:
        nodes = self._matches()
        if not nodes:
            return False
        return "hidden" not in nodes[0].attrs

    def is_enabled(self) -> bool:
        nodes = self._matches()
        if not nodes:
            return False
        return "disabled" not in nodes[0].attrs

    def fill(self, value: str) -> None:
        nodes = self._matches()
        if not nodes:
            raise AssertionError(f"Locator {self._selector!r} missing for fill")
        if "disabled" in nodes[0].attrs:
            raise AssertionError(f"Locator {self._selector!r} is disabled")
        self._page.last_filled[self._selector] = value

    def click(self) -> None:
        nodes = self._matches()
        if not nodes:
            raise AssertionError(f"Locator {self._selector!r} missing for click")
        if "disabled" in nodes[0].attrs or "hidden" in nodes[0].attrs:
            raise AssertionError(f"Locator {self._selector!r} not actionable")
        act = nodes[0].attrs.get("data-healtriage-action")
        if act:
            self._page.last_action = act

    def select_option(self, value: str) -> None:
        nodes = self._matches()
        if not nodes:
            raise AssertionError(f"Locator {self._selector!r} missing for select_option")
        if "disabled" in nodes[0].attrs:
            raise AssertionError(f"Locator {self._selector!r} is disabled")
        if f'value="{value}"' not in self._page.html:
            raise AssertionError(f"Option {value!r} not found in {self._selector!r}")

class _IndexedReplayLocator(_ReplayLocator):
    def __init__(self, page: "_ReplayPage", selector: str, idx: int) -> None:
        super().__init__(page, selector)
        self._idx = idx

    def _matches(self) -> list[_HTMLNode]:
        all_m = super()._matches()
        return [all_m[self._idx]] if 0 <= self._idx < len(all_m) else []

def _walk(node: _HTMLNode) -> list[_HTMLNode]:
    out = [node]
    for ch in node.children:
        out.extend(_walk(ch))
    return out

class _ReplayPage:
    def __init__(self, html: str, base_url: str) -> None:
        self.html = html
        self.url = base_url
        self.last_action = "none"
        self.last_filled: dict[str, str] = {}

    def goto(self, url: str, **_kwargs) -> None:
        self.url = url

    def set_content(self, html: str, **_kwargs) -> None:
        self.html = html

    def locator(self, selector: str) -> _ReplayLocator:
        return _ReplayLocator(self, selector)

    def get_by_role(self, role: str, *, name: str = "") -> _ReplayLocator:
        if role == "button":
            return _ReplayLocator(self, f"button:has-text('{name}')" if name else "button")
        return _ReplayLocator(self, f"[placeholder='{name}']" if name else "input")

    def get_by_test_id(self, tid: str) -> _ReplayLocator:
        return _ReplayLocator(self, f'[data-test="{tid}"]')

    def get_by_placeholder(self, ph: str) -> _ReplayLocator:
        return _ReplayLocator(self, f'[placeholder="{ph}"]')

    def get_by_text(self, text: str) -> _ReplayLocator:
        return _ReplayLocator(self, f"text={text}")

class _ExpectWrapper:
    def __init__(self, loc: _ReplayLocator) -> None:
        self._loc = loc

    def to_be_visible(self) -> None:
        assert self._loc.is_visible(), f"Expected visible: {self._loc._selector}"

    def to_be_enabled(self) -> None:
        assert self._loc.is_visible() and self._loc.is_enabled(), (
            f"Expected enabled: {self._loc._selector}"
        )

    def to_have_text(self, expected: str) -> None:
        txt = self._loc.inner_text()
        assert expected in txt, f"Expected text {expected!r} in {txt!r}"

    def to_contain_text(self, expected: str) -> None:
        self.to_have_text(expected)

    def to_have_count(self, expected: int) -> None:
        cnt = self._loc.count()
        assert cnt == expected, f"Expected count {expected}, got {cnt}"

    def not_to_be_visible(self) -> None:
        assert not self._loc.is_visible(), f"Expected hidden: {self._loc._selector}"

def expect(target: _ReplayLocator) -> _ExpectWrapper:
    return _ExpectWrapper(target)

import pytest

@pytest.fixture()
def page() -> _ReplayPage:
    html = Path(__file__).with_name("target_page.html").read_text(encoding="utf-8")
    return _ReplayPage(html, "https://www.saucedemo.com/")

@pytest.fixture()
def sandbox_env_keys() -> list[str]:
    return sorted(os.environ.keys())
"""


_PLAYWRIGHT_CONFTEST = """
from __future__ import annotations
import os
from pathlib import Path
import pytest
from playwright.sync_api import sync_playwright

@pytest.fixture()
def sandbox_env_keys() -> list[str]:
    return sorted(os.environ.keys())

@pytest.fixture()
def page():
    html = Path(__file__).with_name("target_page.html").read_text(encoding="utf-8")
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context()
        pg = context.new_page()
        pg.route(
            "**/*",
            lambda route: route.fulfill(status=200, content_type="text/html", body=html),
        )
        pg.goto("https://www.saucedemo.com/", wait_until="domcontentloaded")
        try:
            yield pg
        finally:
            context.close()
            browser.close()
"""


def run_generated_test_in_sandbox(
    code: str,
    *,
    page_html: str,
    timeout_s: float = 20.0,
    backend: Literal["replay_dom", "playwright"] = "replay_dom",
    repo_root: Path | None = None,
) -> SubprocessExecResult:
    """Validate AST, strip secrets, and run candidate pytest code in an isolated subprocess."""
    report = validate_generated_test_ast(code)
    if not report.is_safe:
        return SubprocessExecResult(
            executed=False,
            passed=False,
            returncode=-1,
            safety_report=report,
            stderr="Blocked by AST safety gate before execution: " + ", ".join(report.violations),
        )

    stripped_env, stripped_keys = build_stripped_sandbox_env()
    if repo_root is not None:
        stripped_env["PYTHONPATH"] = str(repo_root / "src")
    else:
        src_dir = str(Path(__file__).resolve().parents[2])
        stripped_env["PYTHONPATH"] = src_dir

    with tempfile.TemporaryDirectory(prefix="healtriage_sandbox_") as tmp_dir:
        tmp_path = Path(tmp_dir)
        (tmp_path / "target_page.html").write_text(page_html, encoding="utf-8")
        if backend == "playwright":
            (tmp_path / "conftest.py").write_text(_PLAYWRIGHT_CONFTEST, encoding="utf-8")
            test_src = code
        else:
            # Strip playwright.sync_api import and inject deterministic replay harness
            filtered_lines = [
                ln
                for ln in code.splitlines()
                if "from playwright.sync_api import" not in ln
                and "import playwright.sync_api" not in ln
            ]
            test_src = _REPLAY_DOM_HARNESS + "\n" + "\n".join(filtered_lines)
        (tmp_path / "test_generated_candidate.py").write_text(test_src, encoding="utf-8")

        try:
            proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "pytest",
                    "-p",
                    "no:langsmith",
                    "-q",
                    "-o",
                    "addopts=",
                    f"--confcutdir={tmp_path}",
                    str(tmp_path / "test_generated_candidate.py"),
                ],
                cwd=str(tmp_path),
                env=stripped_env,
                capture_output=True,
                text=True,
                timeout=timeout_s,
                check=False,
            )
            return SubprocessExecResult(
                executed=True,
                passed=proc.returncode == 0,
                returncode=proc.returncode,
                timed_out=False,
                safety_report=report,
                stripped_secret_keys=stripped_keys,
                stdout=proc.stdout,
                stderr=proc.stderr,
            )
        except subprocess.TimeoutExpired as exc:
            return SubprocessExecResult(
                executed=True,
                passed=False,
                returncode=-2,
                timed_out=True,
                safety_report=report,
                stripped_secret_keys=stripped_keys,
                stdout=str(exc.stdout or ""),
                stderr=f"Subprocess timed out after {timeout_s}s",
            )


def evaluate_variants_in_sandbox(
    code: str,
    *,
    variants_html: Mapping[str, str],
    timeout_s: float = 45.0,
    backend: Literal["replay_dom", "playwright"] = "replay_dom",
    repo_root: Path | None = None,
) -> tuple[ASTSafetyReport, dict[str, bool], list[str], str]:
    """Run candidate code once in an isolated subprocess across clean + mutant builds.

    ``variants_html`` maps variant key (e.g. ``"clean"``, ``"mutant_inv_wrong_price"``)
    to HTML snapshot. Returns ``(safety_report, pass_map, stripped_keys, stderr)``.
    """
    report = validate_generated_test_ast(code)
    if not report.is_safe:
        return report, {}, [], "Blocked by AST safety gate: " + ", ".join(report.violations)

    stripped_env, stripped_keys = build_stripped_sandbox_env()
    src_dir = str(
        (repo_root / "src") if repo_root is not None else Path(__file__).resolve().parents[2]
    )
    stripped_env["PYTHONPATH"] = src_dir

    # Runner script executed in ONE isolated subprocess over all builds (clean + mutants)
    clean_lines = [
        ln
        for ln in code.splitlines()
        if "from playwright.sync_api import" not in ln and "import playwright.sync_api" not in ln
    ]
    with tempfile.TemporaryDirectory(prefix="healtriage_batch_") as tmp_dir:
        tmp_path = Path(tmp_dir)
        (tmp_path / "variants.json").write_text(json.dumps(dict(variants_html)), encoding="utf-8")
        if backend == "playwright":
            runner_code = _BATCH_PLAYWRIGHT_RUNNER
            pw_header = (
                "from __future__ import annotations\n"
                "from playwright.sync_api import Page, expect\n\n"
            )
            mod_src = code if "from playwright.sync_api import" in code else pw_header + code
            (tmp_path / "candidate_mod.py").write_text(mod_src, encoding="utf-8")
        else:
            runner_code = _BATCH_REPLAY_RUNNER
            (tmp_path / "candidate_mod.py").write_text(
                _REPLAY_DOM_HARNESS + "\n" + "\n".join(clean_lines),
                encoding="utf-8",
            )
        (tmp_path / "run_batch.py").write_text(runner_code, encoding="utf-8")

        try:
            proc = subprocess.run(
                [sys.executable, str(tmp_path / "run_batch.py")],
                cwd=str(tmp_path),
                env=stripped_env,
                capture_output=True,
                text=True,
                timeout=timeout_s,
                check=False,
            )
            if proc.returncode != 0:
                return report, {}, stripped_keys, proc.stderr or proc.stdout
            parsed = json.loads(proc.stdout.strip().splitlines()[-1])
            return report, {str(k): bool(v) for k, v in parsed.items()}, stripped_keys, proc.stderr
        except subprocess.TimeoutExpired:
            return report, {}, stripped_keys, f"Sandbox timed out after {timeout_s}s"
        except Exception as exc:
            return report, {}, stripped_keys, f"Sandbox error: {exc}"


_BATCH_REPLAY_RUNNER = """
from __future__ import annotations
import inspect
import json
from pathlib import Path
import candidate_mod

variants = json.loads(Path("variants.json").read_text(encoding="utf-8"))
test_fns = [
    fn for name, fn in inspect.getmembers(candidate_mod, inspect.isfunction)
    if name.startswith("test_")
]
results: dict[str, bool] = {}
for key, html in variants.items():
    ok = bool(test_fns)
    for fn in test_fns:
        pg = candidate_mod._ReplayPage(html, "https://www.saucedemo.com/")
        try:
            fn(pg)
        except Exception:
            ok = False
            break
    results[key] = ok
print(json.dumps(results))
"""

_BATCH_PLAYWRIGHT_RUNNER = """
from __future__ import annotations
import inspect
import json
from pathlib import Path
from playwright.sync_api import expect, sync_playwright
import candidate_mod

expect.set_options(timeout=1200)
variants = json.loads(Path("variants.json").read_text(encoding="utf-8"))
test_fns = [
    fn for name, fn in inspect.getmembers(candidate_mod, inspect.isfunction)
    if name.startswith("test_")
]
results: dict[str, bool] = {}
with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    try:
        for key, html in variants.items():
            ok = bool(test_fns)
            ctx = browser.new_context()
            pg = ctx.new_page()
            pg.set_default_timeout(1200)
            pg.set_content(html, wait_until="domcontentloaded")
            for fn in test_fns:
                try:
                    fn(pg)
                except Exception:
                    ok = False
                    break
            ctx.close()
            results[key] = ok
    finally:
        browser.close()
print(json.dumps(results))
"""
