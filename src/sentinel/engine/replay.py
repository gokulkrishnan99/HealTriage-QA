"""Local page snapshot recording and deterministic HTML/HAR replay for CI stability."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from playwright.sync_api import Page, Route


class PageReplayManager:
    """Records HTML pages and replays local HTML or HAR fixtures via Playwright."""

    @staticmethod
    def record_html_snapshot(page: Page, output_path: Path) -> Path:
        """Persist the current page's rendered HTML to disk."""
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(page.content(), encoding="utf-8")
        return output_path

    @staticmethod
    def install_html_replay(page: Page, route_map: Mapping[str, Path]) -> None:
        """Intercept URLs matching ``route_map`` keys and serve local HTML files.

        Installed before ``ChaosDOMMutator``? Install ``ChaosDOMMutator`` *after* or
        use ``ChaosDOMMutator.mutate_html_all()`` directly in replay harnesses; Playwright
        evaluates routes in reverse registration order (last registered runs first).
        """
        resolved_map = {pattern: Path(path) for pattern, path in route_map.items()}
        for pattern, html_file in resolved_map.items():
            if not html_file.is_file():
                raise FileNotFoundError(f"Replay HTML fixture not found: {html_file}")

            def _make_handler(target_file: Path):  # type: ignore[no-untyped-def]
                def _serve(route: Route) -> None:
                    route.fulfill(
                        status=200,
                        headers={"content-type": "text/html; charset=utf-8"},
                        body=target_file.read_text(encoding="utf-8"),
                    )

                return _serve

            page.route(pattern, _make_handler(html_file))

    @staticmethod
    def install_har_replay(page: Page, har_path: Path, *, update: bool = False) -> None:
        """Attach Playwright ``route_from_har`` for deterministic network replay."""
        if not update and not har_path.is_file():
            raise FileNotFoundError(f"HAR replay archive not found: {har_path}")
        page.route_from_har(str(har_path), update=update)
