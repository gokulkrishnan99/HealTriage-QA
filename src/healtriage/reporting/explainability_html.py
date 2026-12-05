"""XSS-safe static Explainability HTML report generator.

Reads persisted ExplainabilityRecords from SQLite KnowledgeStore, redacts
secrets/PII via PIIRedactor, and strictly HTML-escapes every untrusted string
so malicious DOM snippets or logs can never execute JavaScript in a browser.
"""

from __future__ import annotations

import argparse
import html
import sys
from collections.abc import Sequence
from pathlib import Path

from healtriage.knowledge.store import KnowledgeStore
from healtriage.models import ExplainabilityRecord
from healtriage.validation.sanitizer import PIIRedactor


def _safe(value: object, redactor: PIIRedactor) -> str:
    text = "" if value is None else str(value)
    redacted, _ = redactor.redact_text(text)
    return html.escape(redacted, quote=True)


def render_explainability_html(
    records: Sequence[ExplainabilityRecord],
    *,
    title: str = "HealTriage-QA Explainability Report",
    redactor: PIIRedactor | None = None,
) -> str:
    """Render an offline, XSS-safe, self-contained HTML Explainability report."""
    pii = redactor or PIIRedactor()
    safe_title = _safe(title, pii)
    total = len(records)
    avg_conf = (sum(r.confidence for r in records) / total) if total else 0.0
    total_tokens = sum(r.tokens_in + r.tokens_out for r in records)
    total_cost = sum(r.cost_usd for r in records)

    rows_html: list[str] = []
    for rec in records:
        ev_items = []
        for ptr in rec.evidence:
            src = _safe(ptr.source, pii)
            summ = _safe(ptr.summary, pii)
            art = f" <code>[{_safe(ptr.artifact_path, pii)}]</code>" if ptr.artifact_path else ""
            snip = f"<pre class='snip'>{_safe(ptr.snippet, pii)}</pre>" if ptr.snippet else ""
            ev_items.append(f"<li><strong>{src}:</strong> {summ}{art}{snip}</li>")
        ev_block = "<ul>" + "".join(ev_items) + "</ul>" if ev_items else "<em>none</em>"

        gate_block = "<em>n/a</em>"
        if rec.validation_results is not None:
            badges: list[str] = []
            for chk in rec.validation_results.checks:
                css_cls = "badge-pass" if chk.passed else "badge-fail"
                mark = "PASS" if chk.passed else "FAIL"
                badges.append(
                    f"<span class='badge {css_cls}' title='{_safe(chk.detail, pii)}'>"
                    f"{_safe(chk.name, pii)}: {mark}</span>"
                )
            reasons_html = ""
            if rec.validation_results.rejection_reasons:
                r_txt = "; ".join(rec.validation_results.rejection_reasons)
                reasons_html = f"<div class='rej'>{_safe(r_txt, pii)}</div>"
            gate_block = "<div class='gates'>" + " ".join(badges) + "</div>" + reasons_html

        rows_html.append(
            "<tr>"
            f"<td><code>{_safe(rec.decision_id, pii)}</code><br>"
            f"<small>{_safe(rec.timestamp.isoformat(), pii)}</small></td>"
            f"<td>{_safe(rec.agent_name, pii)}</td>"
            f"<td><strong>{_safe(rec.decision, pii)}</strong><br>"
            f"<small>conf={rec.confidence:.3f}</small></td>"
            f"<td>{_safe(rec.why, pii)}<br>"
            f"<small><em>Rec:</em> {_safe(rec.recommendation, pii)}</small></td>"
            f"<td>{ev_block}</td>"
            f"<td>{gate_block}</td>"
            f"<td><code>{_safe(rec.model, pii)}</code><br>"
            f"<small>prompt={_safe(rec.prompt_version, pii)} | "
            f"tok={rec.tokens_in}/{rec.tokens_out} | "
            f"${rec.cost_usd:.4f} | {rec.latency_ms:.1f}ms</small></td>"
            "</tr>"
        )

    table_body = (
        "\n".join(rows_html)
        if rows_html
        else "<tr><td colspan='7'>No ExplainabilityRecords recorded yet.</td></tr>"
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta http-equiv="Content-Security-Policy"
        content="default-src 'none'; style-src 'unsafe-inline';" />
  <title>{safe_title}</title>
  <style>
    body {{
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      margin: 24px; color: #1f2937; background: #f9fafb;
    }}
    h1 {{ margin-bottom: 4px; }}
    .kpis {{ display: flex; gap: 16px; margin: 16px 0 24px; flex-wrap: wrap; }}
    .kpi {{
      background: #fff; border: 1px solid #e5e7eb; border-radius: 8px;
      padding: 12px 18px; min-width: 150px;
    }}
    .kpi .label {{ font-size: 12px; color: #6b7280; text-transform: uppercase; }}
    .kpi .val {{ font-size: 22px; font-weight: 700; margin-top: 4px; }}
    table {{
      width: 100%; border-collapse: collapse; background: #fff;
      border: 1px solid #e5e7eb; font-size: 13px;
    }}
    th, td {{ border: 1px solid #e5e7eb; padding: 10px; vertical-align: top; text-align: left; }}
    th {{ background: #f3f4f6; font-weight: 600; }}
    .gates {{ display: flex; flex-wrap: wrap; gap: 4px; }}
    .badge {{
      display: inline-block; padding: 2px 6px; border-radius: 4px;
      font-size: 11px; font-weight: 600;
    }}
    .badge-pass {{ background: #dcfce7; color: #166534; }}
    .badge-fail {{ background: #fee2e2; color: #991b1b; }}
    .rej {{ color: #991b1b; font-size: 12px; margin-top: 4px; }}
    .snip {{
      background: #f3f4f6; padding: 6px; border-radius: 4px;
      overflow-x: auto; max-width: 340px; white-space: pre-wrap;
    }}
    ul {{ margin: 0; padding-left: 16px; }}
  </style>
</head>
<body>
  <h1>{safe_title}</h1>
  <p>Self-healing, self-explaining test automation with measured trust.</p>
  <div class="kpis">
    <div class="kpi"><div class="label">Decisions</div>
      <div class="val">{total}</div></div>
    <div class="kpi"><div class="label">Avg Confidence</div>
      <div class="val">{avg_conf:.3f}</div></div>
    <div class="kpi"><div class="label">Total Tokens</div>
      <div class="val">{total_tokens}</div></div>
    <div class="kpi"><div class="label">Total LLM Cost</div>
      <div class="val">${total_cost:.4f}</div></div>
  </div>
  <table>
    <thead>
      <tr>
        <th>Decision ID / Time</th>
        <th>Agent</th>
        <th>Decision</th>
        <th>Rationale &amp; Recommendation</th>
        <th>Evidence Pointers</th>
        <th>Validation Gate</th>
        <th>Model / Cost / Latency</th>
      </tr>
    </thead>
    <tbody>
      {table_body}
    </tbody>
  </table>
</body>
</html>
"""


def write_explainability_report(
    store: KnowledgeStore,
    output_path: Path,
    *,
    limit: int = 200,
    title: str = "HealTriage-QA Explainability Report",
) -> Path:
    """Read decisions from ``store`` and write an XSS-safe HTML report to ``output_path``."""
    records = store.list_decisions(limit=limit)
    html_text = render_explainability_html(records, title=title)
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html_text, encoding="utf-8")
    return out


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint to export ``ExplainabilityRecord`` rows into static HTML."""
    parser = argparse.ArgumentParser(
        description="Generate HealTriage-QA Explainability HTML report"
    )
    parser.add_argument(
        "--db", default="data/healtriage.db", help="Path to KnowledgeStore SQLite DB"
    )
    parser.add_argument(
        "--out",
        default="data/explainability_report.html",
        help="Destination HTML file path",
    )
    parser.add_argument("--limit", type=int, default=200, help="Maximum decisions to render")
    args = parser.parse_args(argv)

    db_path = Path(args.db)
    store = KnowledgeStore(db_path=db_path, index_path=db_path.with_suffix(".faiss"))
    out = write_explainability_report(store, Path(args.out), limit=args.limit)
    print(f"[explainability] wrote HTML report to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
