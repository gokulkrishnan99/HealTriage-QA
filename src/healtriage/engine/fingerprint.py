"""Semantic and structural element fingerprinting for Playwright locators."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from healtriage.models import ElementFingerprint

if TYPE_CHECKING:
    from playwright.sync_api import Locator

_FINGERPRINT_SCRIPT = """
(el) => {
  const attrs = {};
  const attrNames = [
    "id", "name", "data-test", "class", "type",
    "placeholder", "aria-label", "role", "href"
  ];
  for (const name of attrNames) {
    const val = el.getAttribute(name);
    if (val !== null && val !== "") {
      attrs[name] = val;
    }
  }
  const neighbors = [];
  const prev = el.previousElementSibling;
  const next = el.nextElementSibling;
  if (prev) {
    const prevTxt = (prev.innerText || "").trim().slice(0, 40);
    neighbors.push(`prev:${prev.tagName.toLowerCase()}:${prevTxt}`);
  }
  if (next) {
    const nextTxt = (next.innerText || "").trim().slice(0, 40);
    neighbors.push(`next:${next.tagName.toLowerCase()}:${nextTxt}`);
  }
  if (el.parentElement) neighbors.push(`parent:${el.parentElement.tagName.toLowerCase()}`);

  const tag = el.tagName.toLowerCase();
  const inputType = (el.getAttribute("type") || "").toLowerCase();
  const role = el.getAttribute("role") || (
    tag === "button" ? "button" :
    tag === "a" ? "link" :
    tag === "select" ? "combobox" :
    tag === "input" && ["submit", "button"].includes(inputType) ? "button" :
    tag === "input" ? "textbox" : null
  );
  const accessibleName = (
    el.getAttribute("aria-label") ||
    el.getAttribute("alt") ||
    el.getAttribute("value") ||
    el.getAttribute("placeholder") ||
    (el.innerText || "").trim()
  ).slice(0, 120) || null;

  return {
    tag: el.tagName.toLowerCase(),
    role,
    accessible_name: accessibleName,
    text: (el.innerText || "").trim().slice(0, 120) || null,
    attributes: attrs,
    neighbors,
  };
}
"""


def capture_element_fingerprint(locator: Locator) -> ElementFingerprint:
    """Capture an ElementFingerprint from the first element matched by ``locator``."""
    target = locator.first
    raw: dict[str, Any] = target.evaluate(_FINGERPRINT_SCRIPT)
    raw_box = target.bounding_box()
    bounding_box: dict[str, float] | None = None
    if raw_box is not None:
        bounding_box = {
            "x": float(raw_box["x"]),
            "y": float(raw_box["y"]),
            "width": float(raw_box["width"]),
            "height": float(raw_box["height"]),
        }

    return ElementFingerprint(
        role=raw.get("role"),
        accessible_name=raw.get("accessible_name"),
        text=raw.get("text"),
        tag=str(raw.get("tag") or "unknown"),
        attributes={str(k): str(v) for k, v in (raw.get("attributes") or {}).items()},
        neighbors=[str(n) for n in (raw.get("neighbors") or [])],
        bounding_box=bounding_box,
    )
