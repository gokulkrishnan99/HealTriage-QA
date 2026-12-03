"""SQLite + FAISS knowledge store and pluggable embedding backends."""

from sentinel.knowledge.embeddings import (
    EmbeddingBackend,
    HashEmbedder,
    SentenceTransformerEmbedder,
    create_embedder,
)
from sentinel.knowledge.store import (
    FaissFlatIPIndex,
    FeedbackEventRecord,
    HumanReviewItem,
    KnowledgeStore,
    LocatorMemoryEntry,
    NumpyFlatIPIndex,
    SimilarFailureMatch,
    StoredFailure,
    ThresholdAuditRecord,
    VectorIndexBackend,
)

__all__ = [
    "EmbeddingBackend",
    "FaissFlatIPIndex",
    "FeedbackEventRecord",
    "HashEmbedder",
    "HumanReviewItem",
    "KnowledgeStore",
    "LocatorMemoryEntry",
    "NumpyFlatIPIndex",
    "SentenceTransformerEmbedder",
    "SimilarFailureMatch",
    "StoredFailure",
    "ThresholdAuditRecord",
    "VectorIndexBackend",
    "create_embedder",
]
