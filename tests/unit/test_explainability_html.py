"""Unit tests verifying XSS escaping and PII scrubbing in Explainability HTML report."""

from __future__ import annotations

from pathlib import Path

from healtriage.knowledge.store import KnowledgeStore
from healtriage.models import (
    EvidencePointer,
    ExplainabilityRecord,
    ValidationCheckResult,
    ValidationGateResult,
)
from healtriage.reporting.explainability_html import (
    main as explainability_main,
)
from healtriage.reporting.explainability_html import (
    render_explainability_html,
    write_explainability_report,
)


def test_explainability_html_escapes_xss_and_redacts_pii(tmp_path: Path) -> None:
    xss_script = "<script>alert('xss')</script>"
    xss_img = '"><img src=x onerror=alert(document.cookie)>'
    secret_email = "leak_user@example.com"
    secret_key = "sk-ant-secretkeyvalue123456"

    record = ExplainabilityRecord(
        decision_id="heal-xss-001",
        agent_name=f"locator_healing {xss_script}",
        decision=f"abstain {xss_img}",
        why=f"DOM injection attempted {xss_script} by {secret_email} key={secret_key}",
        evidence=[
            EvidencePointer(
                source="dom_snapshot",
                summary=f"Found adversarial text {xss_img}",
                artifact_path="artifacts/dom.html",
                snippet=f"<button onclick='alert(1)'>{xss_script}</button>",
            )
        ],
        confidence=0.81,
        validation_results=ValidationGateResult(
            checks=[
                ValidationCheckResult(
                    name="unique_match",
                    passed=False,
                    detail=f"Bad selector {xss_img}",
                )
            ],
            passed=False,
            rejection_reasons=[f"Gate blocked {xss_script}"],
        ),
        recommendation=f"Review manually {xss_img}",
        model="mock-llm-v1",
        prompt_version="heal_v1",
        tokens_in=120,
        tokens_out=30,
        cost_usd=0.0,
        latency_ms=14.2,
    )

    html_doc = render_explainability_html([record], title=f"Report {xss_script}")
    assert "Content-Security-Policy" in html_doc
    assert "default-src 'none'" in html_doc

    # Raw executable XSS payloads must NEVER appear unescaped
    assert "<script>" not in html_doc
    assert "<img src=x" not in html_doc
    assert "onclick='alert(1)'" not in html_doc
    assert "&lt;script&gt;alert(&#x27;xss&#x27;)&lt;/script&gt;" in html_doc
    assert "&quot;&gt;&lt;img src=x onerror=alert(document.cookie)&gt;" in html_doc

    # Secrets and PII must be scrubbed
    assert secret_email not in html_doc
    assert secret_key not in html_doc
    assert "[REDACTED_EMAIL]" in html_doc

    # Persist via KnowledgeStore + CLI
    db_path = tmp_path / "k.db"
    store = KnowledgeStore(db_path=db_path, index_path=tmp_path / "k.faiss")
    store.record_decision(record)
    out_file = tmp_path / "report.html"
    written = write_explainability_report(store, out_file)
    assert written.is_file()
    assert "<script>" not in written.read_text(encoding="utf-8")

    cli_out = tmp_path / "cli_report.html"
    rc = explainability_main(["--db", str(db_path), "--out", str(cli_out)])
    assert rc == 0
    assert cli_out.is_file()
