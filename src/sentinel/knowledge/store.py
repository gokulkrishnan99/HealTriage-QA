"""SQLite + pluggable vector index (NumPy default fallback or lazy FAISS) knowledge store."""

from __future__ import annotations

import json
import os
import sqlite3
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

import numpy as np
import numpy.typing as npt
from pydantic import BaseModel, Field

from sentinel.knowledge.embeddings import EmbeddingBackend, HashEmbedder
from sentinel.models import ElementFingerprint, ExplainabilityRecord, FailureCategory
from sentinel.observability.logging import get_logger
from sentinel.validation.sanitizer import PIIRedactor

_LOGGER = get_logger("sentinel.knowledge.store")
FloatArray = npt.NDArray[np.float32]
IntArray = npt.NDArray[np.int64]


@runtime_checkable
class VectorIndexBackend(Protocol):
    """Protocol shared by ``NumpyFlatIPIndex`` and ``FaissFlatIPIndex``."""

    @property
    def backend_name(self) -> str:
        """Identifier of this index backend ('numpy' or 'faiss')."""

    @property
    def dimension(self) -> int:
        """Expected embedding dimension."""

    @property
    def ntotal(self) -> int:
        """Number of indexed vectors."""

    def add(self, vectors: FloatArray) -> None:
        """Append normalized float32 ``(N, dim)`` vectors to the index."""

    def search(self, query: FloatArray, k: int) -> tuple[FloatArray, IntArray]:
        """Search exact inner-product similarity returning ``(scores, indices)``."""

    def save(self, path: Path) -> None:
        """Persist the index to disk."""


class NumpyFlatIPIndex:
    """Pure NumPy exact inner-product search matching ``faiss.IndexFlatIP``."""

    def __init__(self, dimension: int, *, initial_matrix: FloatArray | None = None) -> None:
        self._dimension = dimension
        if initial_matrix is not None and initial_matrix.size > 0:
            self._matrix: FloatArray = np.ascontiguousarray(
                initial_matrix.reshape(-1, dimension), dtype=np.float32
            )
        else:
            self._matrix = np.zeros((0, dimension), dtype=np.float32)

    @property
    def backend_name(self) -> str:
        return "numpy"

    @property
    def dimension(self) -> int:
        return self._dimension

    @property
    def ntotal(self) -> int:
        return int(self._matrix.shape[0])

    @classmethod
    def load_or_create(cls, path: Path, dimension: int) -> NumpyFlatIPIndex:
        npz_path = path if path.suffix == ".npz" else path.with_suffix(".npz")
        if npz_path.is_file():
            with np.load(npz_path) as data:
                if int(data["dimension"][0]) == dimension:
                    loaded_vecs = np.asarray(data["vectors"], dtype=np.float32)
                    return cls(dimension, initial_matrix=loaded_vecs)
        return cls(dimension)

    def add(self, vectors: FloatArray) -> None:
        arr = np.ascontiguousarray(vectors, dtype=np.float32)
        if arr.ndim == 1:
            arr = arr.reshape(1, self._dimension)
        if arr.shape[1] != self._dimension:
            raise ValueError(f"Expected dim {self._dimension}, got {arr.shape[1]}")
        self._matrix = np.vstack([self._matrix, arr]) if self._matrix.shape[0] > 0 else arr

    def search(self, query: FloatArray, k: int) -> tuple[FloatArray, IntArray]:
        q = np.ascontiguousarray(query, dtype=np.float32)
        if q.ndim == 1:
            q = q.reshape(1, self._dimension)
        n = self.ntotal
        n_queries = int(q.shape[0])
        if n == 0 or k <= 0:
            return np.zeros((n_queries, 0), dtype=np.float32), np.zeros(
                (n_queries, 0), dtype=np.int64
            )
        top_k = min(int(k), n)
        sim_matrix = np.asarray(self._matrix @ q.T, dtype=np.float32)  # (N, Q)
        all_scores = np.zeros((n_queries, top_k), dtype=np.float32)
        all_indices = np.zeros((n_queries, top_k), dtype=np.int64)
        base_idx = np.arange(n, dtype=np.int64)
        for q_i in range(n_queries):
            col = sim_matrix[:, q_i]
            # Sort descending by score, then ascending by 0-based index (matches IndexFlatIP)
            order = np.lexsort((base_idx, -col))[:top_k]
            all_indices[q_i] = order
            all_scores[q_i] = col[order]
        return all_scores, all_indices

    def save(self, path: Path) -> None:
        npz_path = path if path.suffix == ".npz" else path.with_suffix(".npz")
        npz_path.parent.mkdir(parents=True, exist_ok=True)
        np.savez(
            npz_path,
            dimension=np.array([self._dimension], dtype=np.int64),
            vectors=self._matrix,
        )


class FaissFlatIPIndex:
    """Optional FAISS ``IndexFlatIP`` wrapper with lazy module import."""

    def __init__(self, dimension: int, *, existing_index: Any | None = None) -> None:
        import faiss

        self._faiss = faiss
        self._dimension = dimension
        self._index: Any = (
            existing_index if existing_index is not None else faiss.IndexFlatIP(dimension)
        )

    @property
    def backend_name(self) -> str:
        return "faiss"

    @property
    def dimension(self) -> int:
        return self._dimension

    @property
    def ntotal(self) -> int:
        return int(self._index.ntotal)

    @classmethod
    def load_or_create(cls, path: Path, dimension: int) -> FaissFlatIPIndex:
        import faiss

        if path.is_file():
            loaded = faiss.read_index(str(path))
            if int(loaded.d) == dimension:
                return cls(dimension, existing_index=loaded)
        return cls(dimension)

    def add(self, vectors: FloatArray) -> None:
        self._index.add(np.ascontiguousarray(vectors, dtype=np.float32))

    def search(self, query: FloatArray, k: int) -> tuple[FloatArray, IntArray]:
        scores, indices = self._index.search(np.ascontiguousarray(query, dtype=np.float32), int(k))
        return np.asarray(scores, dtype=np.float32), np.asarray(indices, dtype=np.int64)

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._faiss.write_index(self._index, str(path))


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
    """Persisted sanitized failure record stored in SQLite and indexed in vector index."""

    failure_id: str = Field(..., min_length=1)
    test_id: str = Field(..., min_length=1)
    category: FailureCategory
    summary_text: str = Field(..., min_length=1)
    recommended_action: str = Field(..., min_length=1)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class SimilarFailureMatch(BaseModel):
    """Ranked historical failure match returned by vector similarity lookup."""

    failure_id: str
    test_id: str
    category: FailureCategory
    summary_text: str
    recommended_action: str
    similarity: float = Field(..., ge=-1.0, le=1.0)


class KnowledgeStore:
    """Local-first knowledge store backed by SQLite + NumPy/FAISS exact IP index.

    All incoming failure summaries are scrubbed through ``PIIRedactor`` before
    entering SQLite or vector storage so secrets/PII never persist.
    """

    def __init__(
        self,
        db_path: Path,
        index_path: Path | None = None,
        *,
        embedder: EmbeddingBackend | None = None,
        redactor: PIIRedactor | None = None,
        vector_backend: str | None = None,
    ) -> None:
        self.db_path = Path(db_path)
        self.index_path = (
            Path(index_path) if index_path is not None else self.db_path.with_suffix(".faiss")
        )
        self.embedder: EmbeddingBackend = embedder or HashEmbedder()
        self.redactor = redactor or PIIRedactor()
        raw_backend = (
            vector_backend
            if vector_backend is not None
            else os.getenv("SENTINEL_VECTOR_BACKEND", "auto")
        )
        self._requested_backend = raw_backend.strip().lower() or "auto"

        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.index_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()
        self._index: VectorIndexBackend = self._load_or_create_index()
        self.active_vector_backend: str = self._index.backend_name
        _LOGGER.info("KnowledgeStore active vector backend: %s", self.active_vector_backend)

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

    def _load_or_create_index(self) -> VectorIndexBackend:
        dim = self.embedder.dimension
        if self._requested_backend == "numpy":
            return NumpyFlatIPIndex.load_or_create(self.index_path, dim)
        if self._requested_backend == "faiss":
            return FaissFlatIPIndex.load_or_create(self.index_path, dim)
        if self._requested_backend != "auto":
            raise ValueError(
                f"Unsupported vector_backend={self._requested_backend!r}; expected auto|numpy|faiss"
            )
        try:
            return FaissFlatIPIndex.load_or_create(self.index_path, dim)
        except (ImportError, OSError) as exc:
            _LOGGER.warning("FAISS unavailable (%s); falling back to NumPy vector index.", exc)
            return NumpyFlatIPIndex.load_or_create(self.index_path, dim)

    def _save_index(self) -> None:
        self._index.save(self.index_path)

    def record_failure(
        self,
        *,
        test_id: str,
        category: FailureCategory,
        summary_text: str,
        recommended_action: str,
        failure_id: str | None = None,
    ) -> str:
        """Redact, persist to SQLite, and append normalized embedding vector."""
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
        """Return up to ``top_k`` past failures ranked by exact inner-product similarity."""
        if self._index.ntotal == 0 or top_k <= 0:
            return []

        clean_query, _ = self.redactor.redact_text(query_text)
        query_vec = self.embedder.embed([clean_query])
        k = min(top_k, int(self._index.ntotal))
        scores, indices = self._index.search(np.ascontiguousarray(query_vec, dtype=np.float32), k)

        matches: list[SimilarFailureMatch] = []
        with self._connect() as conn:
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
        """Load an ExplainabilityRecord by decision_id if persisted."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT record_json FROM explainability_records WHERE decision_id = ?",
                (decision_id,),
            ).fetchone()
        if row is None:
            return None
        return ExplainabilityRecord.model_validate_json(str(row[0]))

    def list_decisions(
        self,
        *,
        agent_name: str | None = None,
        limit: int = 100,
    ) -> list[ExplainabilityRecord]:
        """List persisted ExplainabilityRecords in reverse chronological order."""
        with self._connect() as conn:
            if agent_name:
                rows = conn.execute(
                    """
                    SELECT record_json FROM explainability_records
                    WHERE agent_name = ? ORDER BY timestamp DESC LIMIT ?
                    """,
                    (agent_name, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT record_json FROM explainability_records
                    ORDER BY timestamp DESC LIMIT ?
                    """,
                    (limit,),
                ).fetchall()
        return [ExplainabilityRecord.model_validate_json(str(r[0])) for r in rows]

    def record_feedback(
        self,
        *,
        decision_id: str,
        accepted: bool,
        reviewer_note: str = "",
    ) -> None:
        """Persist human review feedback on an AI decision for future evals."""
        clean_note, _ = self.redactor.redact_text(reviewer_note)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO human_feedback (decision_id, accepted, reviewer_note, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (decision_id, 1 if accepted else 0, clean_note, datetime.now(UTC).isoformat()),
            )
            conn.commit()

    def save_fingerprint(
        self,
        *,
        locator_key: str,
        page_name: str,
        fingerprint: ElementFingerprint,
        dom_snapshot: str = "",
    ) -> None:
        """Persist a last-known-good ElementFingerprint and redacted DOM snapshot."""
        clean_dom, _ = self.redactor.redact_text(dom_snapshot)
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
                    clean_dom[:4000],
                    datetime.now(UTC).isoformat(),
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
                """
                SELECT fingerprint_json, dom_snapshot FROM element_fingerprints
                WHERE locator_key = ? AND page_name = ?
                """,
                (locator_key, page_name),
            ).fetchone()
        if row is None:
            return None
        fp = ElementFingerprint.model_validate_json(str(row[0]))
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
        clean_reason, _ = self.redactor.redact_text(reason)
        clean_patch, _ = self.redactor.redact_text(patch_text)
        item = HumanReviewItem(
            review_id=f"rev-{uuid.uuid4().hex[:10]}",
            decision_id=decision_id,
            test_id=test_id,
            original_locator=original_locator,
            proposed_locator=proposed_locator,
            confidence=confidence,
            patch_text=clean_patch,
            reason=clean_reason,
        )
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO human_review_queue (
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

    def list_human_reviews(
        self,
        *,
        status: str = "pending",
        limit: int = 50,
    ) -> list[HumanReviewItem]:
        """List human-review queue items matching ``status``."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT review_id, decision_id, test_id, original_locator, proposed_locator,
                       confidence, patch_text, reason, status, created_at
                FROM human_review_queue
                WHERE status = ?
                ORDER BY created_at DESC LIMIT ?
                """,
                (status, limit),
            ).fetchall()
        items: list[HumanReviewItem] = []
        for row in rows:
            items.append(
                HumanReviewItem(
                    review_id=str(row[0]),
                    decision_id=str(row[1]),
                    test_id=str(row[2]),
                    original_locator=str(row[3]),
                    proposed_locator=str(row[4]) if row[4] is not None else None,
                    confidence=float(row[5]),
                    patch_text=str(row[6]),
                    reason=str(row[7]),
                    status=str(row[8]),
                    created_at=datetime.fromisoformat(str(row[9])),
                )
            )
        return items

    def list_failures(self, *, category: FailureCategory | None = None) -> list[StoredFailure]:
        """List all persisted failure summaries (optionally filtered by category)."""
        with self._connect() as conn:
            if category is not None:
                rows = conn.execute(
                    """
                    SELECT failure_id, test_id, category, summary_text,
                           recommended_action, created_at
                    FROM failures WHERE category = ? ORDER BY vector_idx ASC
                    """,
                    (category.value,),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT failure_id, test_id, category, summary_text,
                           recommended_action, created_at
                    FROM failures ORDER BY vector_idx ASC
                    """
                ).fetchall()
        out: list[StoredFailure] = []
        for row in rows:
            out.append(
                StoredFailure(
                    failure_id=str(row[0]),
                    test_id=str(row[1]),
                    category=FailureCategory(str(row[2])),
                    summary_text=str(row[3]),
                    recommended_action=str(row[4]),
                    created_at=datetime.fromisoformat(str(row[5])),
                )
            )
        return out

    def export_decisions_json(self, output_path: Path) -> Path:
        """Export all persisted decisions to JSON for CI artifacts and debugging."""
        records = [r.model_dump(mode="json") for r in self.list_decisions(limit=1000)]
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(records, indent=2), encoding="utf-8")
        return output_path
