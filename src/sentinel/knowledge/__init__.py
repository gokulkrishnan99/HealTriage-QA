"""SQLite + FAISS knowledge store and pluggable embedding backends."""

from sentinel.knowledge.embeddings import (
    EmbeddingBackend,
    HashEmbedder,
    SentenceTransformerEmbedder,
    create_embedder,
)
from sentinel.knowledge.store import (
    FaissFlatIPIndex,
    HumanReviewItem,
    KnowledgeStore,
    NumpyFlatIPIndex,
    SimilarFailureMatch,
    StoredFailure,
    VectorIndexBackend,
)

__all__ = [
    "EmbeddingBackend",
    "FaissFlatIPIndex",
    "HashEmbedder",
    "HumanReviewItem",
    "KnowledgeStore",
    "NumpyFlatIPIndex",
    "SentenceTransformerEmbedder",
    "SimilarFailureMatch",
    "StoredFailure",
    "VectorIndexBackend",
    "create_embedder",
]
