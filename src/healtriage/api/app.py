"""FastAPI application exposing /metrics, /health, /decisions, and /explainability."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Query, Response
from fastapi.responses import HTMLResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from healtriage.knowledge.store import KnowledgeStore
from healtriage.observability.metrics import collect_metrics_registry
from healtriage.reporting.explainability_html import render_explainability_html


def create_app(
    *,
    knowledge_db: Path | None = None,
    benchmarks_db: Path | None = None,
) -> FastAPI:
    """Build the FastAPI observability and explainability app (no Pushgateway)."""
    k_db = (
        knowledge_db
        if knowledge_db is not None
        else Path(os.getenv("HEALTRIAGE_DB_PATH") or "data/healtriage.db")
    )
    b_db = (
        benchmarks_db
        if benchmarks_db is not None
        else Path(os.getenv("HEALTRIAGE_BENCHMARKS_DB_PATH") or "data/benchmarks.db")
    )

    application = FastAPI(
        title="HealTriage-QA Observability API",
        version="0.1.0",
        description="Prometheus /metrics and XSS-safe Explainability reports from local SQLite.",
    )

    @application.get("/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "knowledge_db_exists": k_db.is_file(),
            "benchmarks_db_exists": b_db.is_file(),
        }

    @application.get("/metrics")
    def metrics() -> Response:
        registry = collect_metrics_registry(knowledge_db=k_db, benchmarks_db=b_db)
        payload = generate_latest(registry)
        return Response(content=payload, media_type=CONTENT_TYPE_LATEST)

    @application.get("/decisions")
    def list_decisions(limit: int = Query(default=50, ge=1, le=500)) -> list[dict[str, Any]]:
        if not k_db.is_file():
            return []
        store = KnowledgeStore(db_path=k_db, index_path=k_db.with_suffix(".faiss"))
        return [rec.model_dump(mode="json") for rec in store.list_decisions(limit=limit)]

    @application.get("/explainability", response_class=HTMLResponse)
    def explainability_report(limit: int = Query(default=100, ge=1, le=500)) -> HTMLResponse:
        records = []
        if k_db.is_file():
            store = KnowledgeStore(db_path=k_db, index_path=k_db.with_suffix(".faiss"))
            records = store.list_decisions(limit=limit)
        return HTMLResponse(content=render_explainability_html(records))

    return application


app = create_app()
