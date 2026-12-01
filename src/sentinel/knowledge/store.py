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
from sentinel.models import ElementFingerprint, ExplainabilityRecord, FailureCategory
from sentinel.validation.sanitizer import PIIRedactor


class HumanReviewItem(BaseModel):
    """Queued low-confidence heal proposal awaiting human approval."""

    review_id: str = Field(..., min_length=1)
    decision_id: str = Field(..., min_length=1)
    test_id: str = Field(..., min_length=1)
    original_locator: str = Field(..., min_length=1)
    proposed_locator: str | None = None
    confidence: float = Field(..., ge=0.0, le=1.0)
    patch_text: str = ""
    reason: str = Field(..., min_length=1)
    status: str = "pending"
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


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
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS element_fingerprints (
                    locator_key TEXT NOT NULL,
                    page_name TEXT NOT NULL,
                    fingerprint_json TEXT NOT NULL,
                    dom_snapshot TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (locator_key, page_name)
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS human_review_queue (
                    review_id TEXT PRIMARY KEY,
                    decision_id TEXT NOT NULL,
                    test_id TEXT NOT NULL,
                    original_locator TEXT NOT NULL,
                    proposed_locator TEXT,
                    confidence REAL NOT NULL,
                    patch_text TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    status TEXT NOT NULL,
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

    def save_fingerprint(
        self,
        *,
        locator_key: str,
        page_name: str,
        fingerprint: ElementFingerprint,
        dom_snapshot: str,
    ) -> None:
        """Persist a last-known-good ElementFingerprint and redacted DOM snapshot."""
        clean_dom, _ = self.redactor.redact_text(dom_snapshot)
        now_iso = datetime.now(UTC).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO element_fingerprints (
                    locator_key, page_name, fingerprint_json, dom_snapshot, updated_at
                ) VALUES (?, ?, ?, ?, ?)
                """,
                (
                    locator_key,
                    page_name,
                    fingerprint.model_dump_json(),
                    clean_dom,
                    now_iso,
                ),
            )
            conn.commit()

    def get_fingerprint(
        self,
        *,
        locator_key: str,
        page_name: str,
    ) -> tuple[ElementFingerprint, str] | None:
        """Load the stored ``(ElementFingerprint, dom_snapshot)`` for a locator/page."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT fingerprint_json, dom_snapshot FROM element_fingerprints "
                "WHERE locator_key = ? AND page_name = ?",
                (locator_key, page_name),
            ).fetchone()
        if row is None:
            return None
        fp = ElementFingerprint.model_validate(json.loads(str(row[0])))
        return fp, str(row[1])

    def enqueue_human_review(
        self,
        *,
        decision_id: str,
        test_id: str,
        original_locator: str,
        proposed_locator: str | None,
        confidence: float,
        patch_text: str,
        reason: str,
    ) -> HumanReviewItem:
        """Create a pending human-review record for a low-confidence heal proposal."""
        item = HumanReviewItem(
            review_id=f"rev-{uuid.uuid4().hex[:10]}",
            decision_id=decision_id,
            test_id=test_id,
            original_locator=original_locator,
            proposed_locator=proposed_locator,
            confidence=confidence,
            patch_text=patch_text,
            reason=reason,
        )
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO human_review_queue (
                    review_id, decision_id, test_id, original_locator, proposed_locator,
                    confidence, patch_text, reason, status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    item.review_id,
                    item.decision_id,
                    item.test_id,
                    item.original_locator,
                    item.proposed_locator,
                    item.confidence,
                    item.patch_text,
                    item.reason,
                    item.status,
                    item.created_at.isoformat(),
                ),
            )
            conn.commit()
        return item

    def list_human_reviews(self, *, limit: int = 50) -> list[HumanReviewItem]:
        """List queued human-review heal items ordered newest first."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT review_id, decision_id, test_id, original_locator, proposed_locator, "
                "confidence, patch_text, reason, status, created_at "
                "FROM human_review_queue ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [
            HumanReviewItem(
                review_id=str(r[0]),
                decision_id=str(r[1]),
                test_id=str(r[2]),
                original_locator=str(r[3]),
                proposed_locator=str(r[4]) if r[4] is not None else None,
                confidence=float(r[5]),
                patch_text=str(r[6]),
                reason=str(r[7]),
                status=str(r[8]),
                created_at=datetime.fromisoformat(str(r[9])),
            )
            for r in rows
        ]
