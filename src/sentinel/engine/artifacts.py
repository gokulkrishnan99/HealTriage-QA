"""Failure artifact capture (screenshot, DOM, trace, console, network) and Allure attachments."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, Field

if TYPE_CHECKING:
    from playwright.sync_api import BrowserContext, ConsoleMessage, Page, Request, Response


class NetworkFailureRecord(BaseModel):
    """Failed HTTP response or aborted network request captured during a test run."""

    url: str = Field(..., min_length=1)
    method: str = Field(..., min_length=1)
    status: int | None = None
    failure_text: str | None = None


class FailureArtifactBundle(BaseModel):
    """Self-contained bundle of evidence captured when a test fails."""

    test_id: str = Field(..., min_length=1)
    url: str = ""
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
    screenshot_path: str | None = None
    dom_snapshot_path: str | None = None
    trace_path: str | None = None
    console_errors: list[str] = Field(default_factory=list)
    network_failures: list[NetworkFailureRecord] = Field(default_factory=list)
    failed_locator: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class PageEventCollector:
    """Collects browser console errors and failed network calls from a Playwright Page."""

    def __init__(self) -> None:
        self.console_errors: list[str] = []
        self.network_failures: list[NetworkFailureRecord] = []

    def attach(self, page: Page) -> None:
        """Attach non-intrusive listeners to a Playwright page."""
        page.on("console", self.on_console)
        page.on("response", self.on_response)
        page.on("requestfailed", self.on_request_failed)

    def on_console(self, message: ConsoleMessage) -> None:
        """Record console messages whose type is error."""
        if message.type == "error":
            self.console_errors.append(message.text)

    def on_response(self, response: Response) -> None:
        """Record HTTP responses with status >= 400."""
        if response.status >= 400:
            self.network_failures.append(
                NetworkFailureRecord(
                    url=response.url,
                    method=response.request.method,
                    status=response.status,
                    failure_text=response.status_text,
                )
            )

    def on_request_failed(self, request: Request) -> None:
        """Record aborted or transport-failed requests."""
        self.network_failures.append(
            NetworkFailureRecord(
                url=request.url,
                method=request.method,
                status=None,
                failure_text=request.failure,
            )
        )


def _sanitize_test_id(test_id: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", test_id).strip("_") or "unknown_test"


def _attach_to_allure(
    bundle: FailureArtifactBundle,
    screenshot_bytes: bytes | None,
    dom_html: str | None,
) -> None:
    try:
        import allure
    except ImportError:
        return

    if screenshot_bytes is not None:
        allure.attach(
            screenshot_bytes,
            name="failure_screenshot",
            attachment_type=allure.attachment_type.PNG,
        )
    if dom_html is not None:
        allure.attach(
            dom_html,
            name="failure_dom_snapshot",
            attachment_type=allure.attachment_type.HTML,
        )
    allure.attach(
        bundle.model_dump_json(indent=2),
        name="failure_bundle",
        attachment_type=allure.attachment_type.JSON,
    )


def save_failure_artifacts(
    page: Page,
    context: BrowserContext,
    collector: PageEventCollector,
    test_id: str,
    output_dir: Path,
    failed_locator: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> FailureArtifactBundle:
    """Persist screenshot, DOM HTML, Playwright trace, and JSON bundle on test failure."""
    artifact_dir = output_dir / _sanitize_test_id(test_id)
    artifact_dir.mkdir(parents=True, exist_ok=True)

    screenshot_path: str | None = None
    screenshot_bytes: bytes | None = None
    try:
        png_file = artifact_dir / "screenshot.png"
        screenshot_bytes = page.screenshot(full_page=True)
        png_file.write_bytes(screenshot_bytes)
        screenshot_path = str(png_file)
    except Exception:
        screenshot_bytes = None

    dom_snapshot_path: str | None = None
    dom_html: str | None = None
    try:
        dom_file = artifact_dir / "dom_snapshot.html"
        dom_html = page.content()
        dom_file.write_text(dom_html, encoding="utf-8")
        dom_snapshot_path = str(dom_file)
    except Exception:
        dom_html = None

    trace_path: str | None = None
    try:
        trace_file = artifact_dir / "trace.zip"
        context.tracing.stop(path=str(trace_file))
        trace_path = str(trace_file)
    except Exception:
        trace_path = None

    bundle = FailureArtifactBundle(
        test_id=test_id,
        url=getattr(page, "url", "") or "",
        screenshot_path=screenshot_path,
        dom_snapshot_path=dom_snapshot_path,
        trace_path=trace_path,
        console_errors=list(collector.console_errors),
        network_failures=list(collector.network_failures),
        failed_locator=failed_locator,
        metadata=metadata or {},
    )

    bundle_file = artifact_dir / "bundle.json"
    bundle_file.write_text(
        json.dumps(bundle.model_dump(mode="json"), indent=2),
        encoding="utf-8",
    )
    _attach_to_allure(bundle, screenshot_bytes=screenshot_bytes, dom_html=dom_html)
    return bundle
