"""SQLite + FAISS knowledge store for past failures, similarity search, and decisions."""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import UTC, datetime
from pathlib import Path

import faiss
import numpy as np
from pydantic import BaseModel, Field

from sentinel.knowledge.embeddings import EmbeddingBackend, HashEmbedder
from sentinel.models import ExplainabilityRecord, FailureCategory
from sentinel.validation.sanitizer import PIIRedactor


class StoredFailure(BaseModel):
    """Persisted sanitized failure record stored in SQLite and indexed in FAISS."""

    failure_id: str = Field(..., min_length=1)
    test_id: str = Field(..., min_length=1)
    category: FailureCategory
    summary_text: str = Field(..., min_length=1)
    recommended_action: str = Field(..., min_length=1)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class SimilarFailureMatch(BaseModel):
    """Ranked historical failure match returned by FAISS similarity lookup."""

    failure_id: str
    test_id: str
    category: FailureCategory
    summary_text: str
    recommended_action: str
    similarity: float = Field(..., ge=-1.0, le=1.0)


class KnowledgeStore:
    """Local-first knowledge store backed by SQLite + FAISS ``IndexFlatIP``.

    All incoming failure summaries are scrubbed through ``PIIRedactor`` before
    entering SQLite or FAISS so secrets/PII never persist in the knowledge base.
    """

    def __init__(
        self,
        db_path: Path,
        index_path: Path | None = None,
        *,
        embedder: EmbeddingBackend | None = None,
        redactor: PIIRedactor | None = None,
    ) -> None:
        self.db_path = Path(db_path)
        self.index_path = (
            Path(index_path) if index_path is not None else self.db_path.with_suffix(".faiss")
        )
        self.embedder: EmbeddingBackend = embedder or HashEmbedder()
        self.redactor = redactor or PIIRedactor()

        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.index_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()
        self._index = self._load_or_create_index()

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.db_path)

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS failures (
                    vector_idx INTEGER PRIMARY KEY AUTOINCREMENT,
                    failure_id TEXT UNIQUE NOT NULL,
                    test_id TEXT NOT NULL,
                    category TEXT NOT NULL,
                    summary_text TEXT NOT NULL,
                    recommended_action TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS explainability_records (
                    decision_id TEXT PRIMARY KEY,
                    timestamp TEXT NOT NULL,
                    agent_name TEXT NOT NULL,
                    decision TEXT NOT NULL,
                    confidence REAL NOT NULL,
                    model TEXT NOT NULL,
                    prompt_version TEXT NOT NULL,
                    cost_usd REAL NOT NULL,
                    latency_ms REAL NOT NULL,
                    record_json TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS human_feedback (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    decision_id TEXT NOT NULL,
                    accepted INTEGER NOT NULL,
                    reviewer_note TEXT DEFAULT '',
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def _load_or_create_index(self) -> faiss.Index:
        if self.index_path.is_file():
            loaded = faiss.read_index(str(self.index_path))
            if int(loaded.d) == self.embedder.dimension:
                return loaded
        return faiss.IndexFlatIP(self.embedder.dimension)

    def _save_index(self) -> None:
        faiss.write_index(self._index, str(self.index_path))

    def record_failure(
        self,
        *,
        test_id: str,
        category: FailureCategory,
        summary_text: str,
        recommended_action: str,
        failure_id: str | None = None,
    ) -> str:
        """Redact, persist to SQLite, and add embedding vector to FAISS."""
        fid = failure_id or f"fail-{uuid.uuid4().hex[:10]}"
        clean_summary, _ = self.redactor.redact_text(summary_text)
        clean_action, _ = self.redactor.redact_text(recommended_action)
        now_iso = datetime.now(UTC).isoformat()

        vec = self.embedder.embed([clean_summary])
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO failures (
                    failure_id, test_id, category, summary_text, recommended_action, created_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (fid, test_id, category.value, clean_summary, clean_action, now_iso),
            )
            conn.commit()

        self._index.add(np.ascontiguousarray(vec, dtype=np.float32))
        self._save_index()
        return fid

    def search_similar(
        self,
        query_text: str,
        *,
        top_k: int = 3,
        min_similarity: float = 0.15,
    ) -> list[SimilarFailureMatch]:
        """Return up to ``top_k`` past failures ranked by cosine similarity."""
        if self._index.ntotal == 0 or top_k <= 0:
            return []

        clean_query, _ = self.redactor.redact_text(query_text)
        query_vec = self.embedder.embed([clean_query])
        k = min(top_k, int(self._index.ntotal))
        scores, indices = self._index.search(np.ascontiguousarray(query_vec, dtype=np.float32), k)

        matches: list[SimilarFailureMatch] = []
        with self._connect() as conn:
            # SQLite AUTOINCREMENT starts at 1; FAISS index positions are 0-based
            rows = conn.execute(
                "SELECT failure_id, test_id, category, summary_text, recommended_action "
                "FROM failures ORDER BY vector_idx ASC"
            ).fetchall()

        for score, idx in zip(scores[0], indices[0], strict=True):
            row_idx = int(idx)
            sim = float(score)
            if row_idx < 0 or row_idx >= len(rows) or sim < min_similarity:
                continue
            fid, test_id, cat_raw, summary, action = rows[row_idx]
            matches.append(
                SimilarFailureMatch(
                    failure_id=str(fid),
                    test_id=str(test_id),
                    category=FailureCategory(str(cat_raw)),
                    summary_text=str(summary),
                    recommended_action=str(action),
                    similarity=round(max(-1.0, min(1.0, sim)), 4),
                )
            )
        return matches

    def record_decision(self, record: ExplainabilityRecord) -> None:
        """Persist an ExplainabilityRecord into SQLite for audit and reporting."""
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO explainability_records (
                    decision_id, timestamp, agent_name, decision, confidence,
                    model, prompt_version, cost_usd, latency_ms, record_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record.decision_id,
                    record.timestamp.isoformat(),
                    record.agent_name,
                    record.decision,
                    record.confidence,
                    record.model,
                    record.prompt_version,
                    record.cost_usd,
                    record.latency_ms,
                    record.model_dump_json(),
                ),
            )
            conn.commit()

    def get_decision(self, decision_id: str) -> ExplainabilityRecord | None:
        """Retrieve an ExplainabilityRecord by ``decision_id``."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT record_json FROM explainability_records WHERE decision_id = ?",
                (decision_id,),
            ).fetchone()
        if row is None:
            return None
        return ExplainabilityRecord.model_validate(json.loads(str(row[0])))

    def list_decisions(
        self,
        *,
        agent_name: str | None = None,
        limit: int = 50,
    ) -> list[ExplainabilityRecord]:
        """List recent ExplainabilityRecords ordered newest first."""
        with self._connect() as conn:
            if agent_name is not None:
                rows = conn.execute(
                    "SELECT record_json FROM explainability_records "
                    "WHERE agent_name = ? ORDER BY timestamp DESC LIMIT ?",
                    (agent_name, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT record_json FROM explainability_records "
                    "ORDER BY timestamp DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        return [ExplainabilityRecord.model_validate(json.loads(str(r[0]))) for r in rows]
