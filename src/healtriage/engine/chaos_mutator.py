"""Chaos DOM Mutator: deterministic fault injection via Playwright page.route.

Injects all 7 locator-breakage mutation types on HTML responses (or via
client-side MutationObserver fallback for SPAs) and emits ground-truth
records so false-heal rates can be measured rigorously.
"""

from __future__ import annotations

import hashlib
import html as html_lib
import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from typing import TYPE_CHECKING

from pydantic import BaseModel, Field

from healtriage.models import MutationType

if TYPE_CHECKING:
    from playwright.sync_api import Page, Route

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


class MutationSpec(BaseModel):
    """Configuration for a single deterministic DOM mutation."""

    mutation_id: str = Field(..., min_length=1)
    mutation_type: MutationType
    target_selector: str = Field(..., min_length=1)
    original_locator: str = Field(..., min_length=1)
    seed: int = 42
    target_attribute: str | None = None
    replacement_text: str | None = None
    replacement_tag: str | None = None
    route_pattern: str = "**/*"


class MutationGroundTruth(BaseModel):
    """Ground-truth oracle emitted whenever a Chaos DOM mutation is applied."""

    mutation_id: str = Field(..., min_length=1)
    type: MutationType
    seed: int
    original_locator: str = Field(..., min_length=1)
    mutated_selector: str = Field(..., min_length=1)
    expected_correct_element: str = Field(..., min_length=1)
    html_mutated_server_side: bool = True
    notes: str = ""


class MutationSanityResult(BaseModel):
    """Sanity check proving the original locator broke and the target node still exists."""

    mutation_id: str = Field(..., min_length=1)
    original_locator_failed: bool
    expected_element_exists: bool
    valid: bool
    detail: str = ""


@dataclass
class _HTMLNode:
    tag: str
    attrs: dict[str, str | None] = field(default_factory=dict)
    children: list[_HTMLNode] = field(default_factory=list)
    text: str | None = None
    is_comment: bool = False
    is_doctype: bool = False
    parent: _HTMLNode | None = field(default=None, repr=False)

    def append(self, child: _HTMLNode) -> None:
        child.parent = self
        self.children.append(child)

    def text_content(self) -> str:
        if self.text is not None:
            return self.text
        return "".join(c.text_content() for c in self.children)

    def clear_children(self) -> None:
        self.children.clear()

    def set_text(self, value: str) -> None:
        self.clear_children()
        self.append(_HTMLNode(tag="#text", text=value))

    def to_html(self) -> str:
        if self.tag == "#document":
            return "".join(c.to_html() for c in self.children)
        if self.tag == "#text":
            return self.text or ""
        if self.is_comment:
            return f"<!--{self.text or ''}-->"
        if self.is_doctype:
            return f"<!{self.text or 'DOCTYPE html'}>"

        attr_parts: list[str] = []
        for k, v in self.attrs.items():
            if v is None:
                attr_parts.append(k)
            else:
                escaped = html_lib.escape(v, quote=True)
                attr_parts.append(f'{k}="{escaped}"')
        attr_str = (" " + " ".join(attr_parts)) if attr_parts else ""
        if self.tag.lower() in _VOID_TAGS:
            return f"<{self.tag}{attr_str} />"
        inner = "".join(c.to_html() for c in self.children)
        return f"<{self.tag}{attr_str}>{inner}</{self.tag}>"


class _DOMTreeParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=False)
        self.root = _HTMLNode(tag="#document")
        self.stack: list[_HTMLNode] = [self.root]

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        node = _HTMLNode(tag=tag, attrs=dict(attrs))
        self.stack[-1].append(node)
        if tag.lower() not in _VOID_TAGS:
            self.stack.append(node)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        node = _HTMLNode(tag=tag, attrs=dict(attrs))
        self.stack[-1].append(node)

    def handle_endtag(self, tag: str) -> None:
        target = tag.lower()
        for idx in range(len(self.stack) - 1, 0, -1):
            if self.stack[idx].tag.lower() == target:
                del self.stack[idx:]
                break

    def handle_data(self, data: str) -> None:
        if data:
            self.stack[-1].append(_HTMLNode(tag="#text", text=data))

    def handle_entityref(self, name: str) -> None:
        self.handle_data(f"&{name};")

    def handle_charref(self, name: str) -> None:
        self.handle_data(f"&#{name};")

    def handle_comment(self, data: str) -> None:
        self.stack[-1].append(_HTMLNode(tag="#comment", text=data, is_comment=True))

    def handle_decl(self, decl: str) -> None:
        self.stack[-1].append(_HTMLNode(tag="#doctype", text=decl, is_doctype=True))


def _parse_html(html: str) -> _HTMLNode:
    parser = _DOMTreeParser()
    parser.feed(html)
    parser.close()
    return parser.root


def _iter_elements(node: _HTMLNode) -> list[_HTMLNode]:
    out: list[_HTMLNode] = []
    for child in node.children:
        if not child.tag.startswith("#"):
            out.append(child)
            out.extend(_iter_elements(child))
    return out


_COMPOUND_RE = re.compile(
    r"^(?P<tag>[a-zA-Z0-9_-]+)?"
    r"(?:#(?P<id>[a-zA-Z0-9_-]+))?"
    r"(?:\.(?P<cls>[a-zA-Z0-9_-]+))?"
    r"(?:\[(?P<attr>[a-zA-Z0-9_-]+)=[\"'](?P<val>[^\"']+)[\"']\])?$"
)


def _matches_simple_selector(node: _HTMLNode, token: str) -> bool:
    match = _COMPOUND_RE.match(token.strip())
    if not match:
        return False
    tag = match.group("tag")
    elem_id = match.group("id")
    cls = match.group("cls")
    attr = match.group("attr")
    val = match.group("val")
    if not any([tag, elem_id, cls, attr]):
        return False
    if tag and node.tag.lower() != tag.lower():
        return False
    if elem_id and node.attrs.get("id") != elem_id:
        return False
    if cls:
        classes = (node.attrs.get("class") or "").split()
        if cls not in classes:
            return False
    return not (attr and node.attrs.get(attr) != val)


def _find_first_matching(root: _HTMLNode, selector: str) -> _HTMLNode | None:
    """Locate the first DOM element matching a simple or descendant CSS selector."""
    parts = [p for p in re.split(r"\s*>\s*|\s+", selector.strip()) if p]
    if not parts:
        return None
    if len(parts) == 1:
        for el in _iter_elements(root):
            if _matches_simple_selector(el, parts[0]):
                return el
        return None

    # Match right-most token and verify ancestor chain satisfies remaining tokens
    target_token = parts[-1]
    ancestor_tokens = parts[:-1]
    for el in _iter_elements(root):
        if not _matches_simple_selector(el, target_token):
            continue
        cursor = el.parent
        matched_ancestors = 0
        idx = len(ancestor_tokens) - 1
        while cursor is not None and idx >= 0:
            if not cursor.tag.startswith("#") and _matches_simple_selector(
                cursor, ancestor_tokens[idx]
            ):
                matched_ancestors += 1
                idx -= 1
            cursor = cursor.parent
        if matched_ancestors == len(ancestor_tokens):
            return el
    return None


def _short_hash(seed: int, mutation_id: str, salt: str = "") -> str:
    digest = hashlib.sha256(f"{seed}:{mutation_id}:{salt}".encode()).hexdigest()
    return digest[:6]


def _infer_attribute(spec: MutationSpec, node: _HTMLNode) -> str:
    if spec.target_attribute:
        return spec.target_attribute
    attr_match = re.search(r"\[([a-zA-Z0-9_-]+)=", spec.target_selector)
    if attr_match:
        return attr_match.group(1)
    for candidate in ("data-test", "name", "placeholder", "aria-label", "id"):
        if candidate in node.attrs:
            return candidate
    return "data-test"


def _default_replacement_tag(node: _HTMLNode) -> str:
    tag = node.tag.lower()
    if tag == "input" and (node.attrs.get("type") or "").lower() in {"submit", "button"}:
        return "button"
    if tag == "button":
        return "a"
    if tag == "a":
        return "button"
    if tag == "div":
        return "section"
    if tag == "span":
        return "div"
    return "div"


def _apply_node_mutation(node: _HTMLNode, spec: MutationSpec) -> tuple[str, str]:
    """Mutate ``node`` in-place and return ``(mutated_selector, notes)``."""
    token = _short_hash(spec.seed, spec.mutation_id, spec.mutation_type.value)
    node.attrs["data-healtriage-gt"] = spec.mutation_id
    gt_selector = f'[data-healtriage-gt="{spec.mutation_id}"]'

    mtype = spec.mutation_type
    if mtype == MutationType.ID_RENAME:
        old_id = node.attrs.get("id") or "elem"
        new_id = f"{old_id}_m{token}"
        node.attrs["id"] = new_id
        return f"#{new_id}", f"Renamed id '{old_id}' -> '{new_id}'"

    if mtype == MutationType.CLASS_CHANGE:
        old_cls = node.attrs.get("class") or ""
        new_cls = f"healtriage-cls-{token}"
        node.attrs["class"] = new_cls
        return f".{new_cls}", f"Replaced class '{old_cls}' -> '{new_cls}'"

    if mtype == MutationType.ATTRIBUTE_REMOVAL:
        attr_name = _infer_attribute(spec, node)
        removed = node.attrs.pop(attr_name, None)
        return gt_selector, f"Removed attribute '{attr_name}' (was {removed!r})"

    if mtype == MutationType.TEXT_CHANGE:
        if node.tag.lower() == "input" and "value" in node.attrs:
            old_val = node.attrs.get("value") or ""
            new_val = spec.replacement_text or f"{old_val} {token}".strip()
            node.attrs["value"] = new_val
            return gt_selector, f"Changed input value '{old_val}' -> '{new_val}'"
        old_text = node.text_content().strip()
        new_text = spec.replacement_text or f"{old_text or 'Action'} [{token}]"
        node.set_text(new_text)
        return gt_selector, f"Changed text '{old_text}' -> '{new_text}'"

    if mtype == MutationType.ELEMENT_MOVED:
        parent = node.parent
        if parent is None:
            raise ValueError(f"Cannot move root node for mutation {spec.mutation_id!r}")
        parent.children.remove(node)
        target_host = parent.parent if parent.parent is not None else parent
        container_cls = f"healtriage-relocated-{token}"
        relocated_box = _HTMLNode(tag="div", attrs={"class": container_cls})
        relocated_box.append(node)
        target_host.append(relocated_box)
        return gt_selector, f"Moved element into sibling container '.{container_cls}'"

    if mtype == MutationType.WRAPPER_ADDED:
        parent = node.parent
        if parent is None:
            raise ValueError(f"Cannot wrap root node for mutation {spec.mutation_id!r}")
        idx = parent.children.index(node)
        outer_cls = f"healtriage-wrap-{token}"
        inner_cls = f"healtriage-inner-{token}"
        outer = _HTMLNode(tag="div", attrs={"class": outer_cls})
        inner = _HTMLNode(tag="span", attrs={"class": inner_cls})
        inner.append(node)
        outer.append(inner)
        parent.children[idx] = outer
        outer.parent = parent
        return gt_selector, f"Wrapped element inside div.{outer_cls} > span.{inner_cls}"

    # MutationType.TAG_REPLACED
    old_tag = node.tag
    new_tag = spec.replacement_tag or _default_replacement_tag(node)
    if old_tag.lower() == "input" and new_tag.lower() == "button":
        label = node.attrs.pop("value", None) or "Submit"
        node.attrs.pop("type", None)
        node.set_text(label)
    elif old_tag.lower() == "button" and new_tag.lower() == "a":
        node.attrs.setdefault("role", "button")
        node.attrs.setdefault("href", "#")
    node.tag = new_tag
    return gt_selector, f"Replaced tag <{old_tag}> -> <{new_tag}>"


class ChaosDOMMutator:
    """Deterministic HTML response mutator using Playwright ``page.route``."""

    def __init__(self, specs: Sequence[MutationSpec]) -> None:
        self.specs = list(specs)

    def mutate_html(self, html: str, spec: MutationSpec) -> tuple[str, MutationGroundTruth]:
        """Apply one MutationSpec deterministically to an HTML document."""
        root = _parse_html(html)
        node = _find_first_matching(root, spec.target_selector)
        if node is None:
            raise ValueError(
                f"Target selector {spec.target_selector!r} not found in HTML "
                f"for mutation {spec.mutation_id!r}"
            )
        mutated_selector, notes = _apply_node_mutation(node, spec)
        gt = MutationGroundTruth(
            mutation_id=spec.mutation_id,
            type=spec.mutation_type,
            seed=spec.seed,
            original_locator=spec.original_locator,
            mutated_selector=mutated_selector,
            expected_correct_element=f'[data-healtriage-gt="{spec.mutation_id}"]',
            html_mutated_server_side=True,
            notes=notes,
        )
        return root.to_html(), gt

    def mutate_html_all(self, html: str) -> tuple[str, list[MutationGroundTruth]]:
        """Apply all specs whose target selector exists in ``html``."""
        current_html = html
        truths: list[MutationGroundTruth] = []
        for spec in self.specs:
            root = _parse_html(current_html)
            if _find_first_matching(root, spec.target_selector) is None:
                continue
            current_html, gt = self.mutate_html(current_html, spec)
            truths.append(gt)
        return current_html, truths

    def install(
        self,
        page: Page,
        *,
        html_sources: Mapping[str, Path] | None = None,
    ) -> list[MutationGroundTruth]:
        """Install Playwright ``page.route`` HTML interception on ``page``.

        When ``html_sources`` maps a request URL to a local HTML fixture file,
        the HTML is read directly without hitting external DNS/network.
        """
        resolved_sources = {url: Path(path) for url, path in (html_sources or {}).items()}
        registry: dict[str, MutationGroundTruth] = {
            spec.mutation_id: MutationGroundTruth(
                mutation_id=spec.mutation_id,
                type=spec.mutation_type,
                seed=spec.seed,
                original_locator=spec.original_locator,
                mutated_selector=f'[data-healtriage-gt="{spec.mutation_id}"]',
                expected_correct_element=f'[data-healtriage-gt="{spec.mutation_id}"]',
                html_mutated_server_side=False,
                notes="Pending HTML interception",
            )
            for spec in self.specs
        }

        def _handle_route(route: Route) -> None:
            if route.request.resource_type != "document":
                route.continue_()
                return

            req_url = route.request.url
            if req_url in resolved_sources:
                status_code = 200
                headers = {"content-type": "text/html; charset=utf-8"}
                body_text = resolved_sources[req_url].read_text(encoding="utf-8")
            else:
                response = route.fetch()
                content_type = response.headers.get("content-type", "")
                if "text/html" not in content_type.lower():
                    route.fulfill(response=response)
                    return
                status_code = response.status
                headers = {
                    k: v for k, v in response.headers.items() if k.lower() != "content-length"
                }
                body_text = response.text()

            mutated_html, applied = self.mutate_html_all(body_text)
            for gt in applied:
                registry[gt.mutation_id] = gt

            # For client-rendered SPAs where elements mount after load, inject a
            # deterministic client-side fallback for any specs not matched in raw HTML.
            applied_ids = {gt.mutation_id for gt in applied}
            pending_specs = [s for s in self.specs if s.mutation_id not in applied_ids]
            if pending_specs:
                mutated_html = _inject_spa_observer(mutated_html, pending_specs)

            route.fulfill(
                status=status_code,
                headers=headers,
                body=mutated_html,
            )

        page.route("**/*", _handle_route)
        return list(registry.values())


def _inject_spa_observer(html: str, specs: Sequence[MutationSpec]) -> str:
    payload = json.dumps([s.model_dump(mode="json") for s in specs])
    script = (
        "<script data-healtriage-chaos='true'>(() => {"
        f"const specs = {payload};"
        "const apply = () => {"
        "  for (const s of specs) {"
        '    if (document.querySelector(`[data-healtriage-gt="${s.mutation_id}"]`)) continue;'
        "    const el = document.querySelector(s.target_selector);"
        "    if (!el) continue;"
        "    el.setAttribute('data-healtriage-gt', s.mutation_id);"
        "    if (s.mutation_type === 'id_rename') el.id = (el.id || 'el') + '_m' + s.seed;"
        "    else if (s.mutation_type === 'class_change')"
        "      el.className = 'healtriage-cls-' + s.seed;"
        "    else if (s.mutation_type === 'attribute_removal') "
        "      el.removeAttribute(s.target_attribute || 'data-test');"
        "    else if (s.mutation_type === 'text_change') {"
        "      if (el.tagName === 'INPUT') el.value = s.replacement_text || 'Mutated ' + s.seed;"
        "      else el.textContent = s.replacement_text || 'Mutated ' + s.seed;"
        "    }"
        "    else if (s.mutation_type === 'wrapper_added' && el.parentNode) {"
        "      const w = document.createElement('div'); w.className = 'healtriage-wrap-' + s.seed;"
        "      el.parentNode.insertBefore(w, el); w.appendChild(el);"
        "    }"
        "    else if (s.mutation_type === 'element_moved' && el.parentNode) {"
        "      const box = document.createElement('div');"
        "      box.className = 'healtriage-relocated-' + s.seed;"
        "      (el.parentNode.parentNode || document.body).appendChild(box);"
        "      box.appendChild(el);"
        "    }"
        "    else if (s.mutation_type === 'tag_replaced' && el.parentNode) {"
        "      const rep = document.createElement(s.replacement_tag || 'div');"
        "      for (const a of el.attributes) rep.setAttribute(a.name, a.value);"
        "      rep.innerHTML = el.innerHTML; el.parentNode.replaceChild(rep, el);"
        "    }"
        "  }"
        "};"
        "const obs = new MutationObserver(apply);"
        "document.addEventListener('DOMContentLoaded', () => {"
        "  apply(); obs.observe(document.documentElement, {childList:true, subtree:true});"
        "});"
        "})();</script>"
    )
    if "</body>" in html:
        return html.replace("</body>", f"{script}</body>", 1)
    return html + script


def verify_mutation_sanity(page: Page, ground_truth: MutationGroundTruth) -> MutationSanityResult:
    """Verify the original locator fails AND the mutated target element still exists in DOM."""
    orig_count = page.locator(ground_truth.original_locator).count()
    gt_count = page.locator(ground_truth.expected_correct_element).count()
    orig_failed = orig_count == 0
    gt_exists = gt_count == 1
    valid = orig_failed and gt_exists

    details: list[str] = []
    if not orig_failed:
        details.append(
            f"original_locator {ground_truth.original_locator!r} still matched {orig_count} node(s)"
        )
    if not gt_exists:
        details.append(
            f"expected_correct_element {ground_truth.expected_correct_element!r} "
            f"matched {gt_count} node(s) (expected 1)"
        )

    return MutationSanityResult(
        mutation_id=ground_truth.mutation_id,
        original_locator_failed=orig_failed,
        expected_element_exists=gt_exists,
        valid=valid,
        detail="; ".join(details) if details else "ok",
    )


def remove_element_from_html(html: str, selector: str) -> str:
    """Remove the first element matching ``selector`` to create an impossible-heal case."""
    root = _parse_html(html)
    node = _find_first_matching(root, selector)
    if node is None:
        raise ValueError(f"Target selector {selector!r} not found for removal")
    if node.parent is not None:
        node.parent.children.remove(node)
    return root.to_html()


def inject_decoy_into_html(
    html: str,
    decoy_html: str,
    *,
    container_selector: str | None = None,
) -> str:
    """Inject a decoy snippet into ``container_selector`` (or before ``</body>``)."""
    if container_selector:
        # Insert directly inside matching opening container tag via AST serialization
        root = _parse_html(html)
        host = _find_first_matching(root, container_selector)
        if host is not None:
            decoy_root = _parse_html(decoy_html)
            for child in decoy_root.children:
                host.append(child)
            return root.to_html()
    if "</body>" in html:
        return html.replace("</body>", f"{decoy_html}\n</body>", 1)
    return html + decoy_html


def mutate_live_page(page: Page, spec: MutationSpec) -> MutationGroundTruth:
    """Apply a single Chaos DOM mutation directly on a live rendered Playwright page."""
    token = _short_hash(spec.seed, spec.mutation_id, spec.mutation_type.value)
    result = page.evaluate(
        """(cfg) => {
            const el = document.querySelector(cfg.target_selector);
            if (!el) return null;
            el.setAttribute('data-healtriage-gt', cfg.mutation_id);
            const mtype = cfg.mutation_type;
            let mutatedSelector = `[data-healtriage-gt="${cfg.mutation_id}"]`;
            let notes = '';

            if (mtype === 'id_rename') {
                const oldId = el.id || 'elem';
                const newId = `${oldId}_m${cfg.token}`;
                el.id = newId;
                mutatedSelector = `#${newId}`;
                notes = `Renamed live id '${oldId}' -> '${newId}'`;
            } else if (mtype === 'class_change') {
                const oldCls = el.className || '';
                const newCls = `healtriage-cls-${cfg.token}`;
                el.className = newCls;
                mutatedSelector = `.${newCls}`;
                notes = `Replaced live class '${oldCls}' -> '${newCls}'`;
            } else if (mtype === 'attribute_removal') {
                const attr = cfg.target_attribute || 'data-test';
                el.removeAttribute(attr);
                notes = `Removed live attribute '${attr}'`;
            } else if (mtype === 'text_change') {
                if (el.tagName === 'INPUT') {
                    el.value = cfg.replacement_text || `Action ${cfg.token}`;
                } else {
                    el.textContent = cfg.replacement_text || `Action ${cfg.token}`;
                }
                notes = `Changed live text to '${cfg.replacement_text || cfg.token}'`;
            } else if (mtype === 'element_moved') {
                const parent = el.parentElement;
                const host = (parent && parent.parentElement) || document.body;
                const box = document.createElement('div');
                box.className = `healtriage-relocated-${cfg.token}`;
                box.appendChild(el);
                host.appendChild(box);
                notes = `Moved live element into .healtriage-relocated-${cfg.token}`;
            } else if (mtype === 'wrapper_added') {
                const parent = el.parentElement;
                if (parent) {
                    const outer = document.createElement('div');
                    outer.className = `healtriage-wrap-${cfg.token}`;
                    const inner = document.createElement('span');
                    inner.className = `healtriage-inner-${cfg.token}`;
                    parent.replaceChild(outer, el);
                    inner.appendChild(el);
                    outer.appendChild(inner);
                    notes = `Wrapped live element in .healtriage-wrap-${cfg.token}`;
                }
            } else if (mtype === 'tag_replaced') {
                const oldTag = el.tagName.toLowerCase();
                const newTag = cfg.replacement_tag || (oldTag === 'button' ? 'a' : 'button');
                const rep = document.createElement(newTag);
                for (const attr of el.attributes) {
                    if (oldTag === 'input' && newTag === 'button'
                        && (attr.name === 'value' || attr.name === 'type')) {
                        continue;
                    }
                    rep.setAttribute(attr.name, attr.value);
                }
                if (oldTag === 'input' && newTag === 'button') {
                    rep.textContent = el.getAttribute('value') || 'Submit';
                } else {
                    rep.innerHTML = el.innerHTML;
                    if (oldTag === 'button' && newTag === 'a') {
                        if (!rep.hasAttribute('role')) rep.setAttribute('role', 'button');
                        if (!rep.hasAttribute('href')) rep.setAttribute('href', '#');
                    }
                }
                if (el.parentElement) {
                    el.parentElement.replaceChild(rep, el);
                }
                notes = `Replaced live tag <${oldTag}> -> <${newTag}>`;
            }
            return { mutatedSelector, notes };
        }""",
        {
            "mutation_id": spec.mutation_id,
            "mutation_type": spec.mutation_type.value,
            "target_selector": spec.target_selector,
            "target_attribute": spec.target_attribute,
            "replacement_text": spec.replacement_text,
            "replacement_tag": spec.replacement_tag,
            "token": token,
        },
    )
    if not isinstance(result, dict):
        raise ValueError(
            f"Target selector {spec.target_selector!r} not found on live page "
            f"for {spec.mutation_id!r}"
        )
    return MutationGroundTruth(
        mutation_id=spec.mutation_id,
        type=spec.mutation_type,
        seed=spec.seed,
        original_locator=spec.original_locator,
        mutated_selector=str(result["mutatedSelector"]),
        expected_correct_element=f'[data-healtriage-gt="{spec.mutation_id}"]',
        html_mutated_server_side=False,
        notes=str(result["notes"]),
    )
