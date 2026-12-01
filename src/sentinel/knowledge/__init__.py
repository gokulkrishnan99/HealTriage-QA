"""SQLite + FAISS knowledge store and pluggable embedding backends."""

from sentinel.knowledge.embeddings import (
    EmbeddingBackend,
    HashEmbedder,
    SentenceTransformerEmbedder,
    create_embedder,
)
from sentinel.knowledge.store import (
    HumanReviewItem,
    KnowledgeStore,
    SimilarFailureMatch,
    StoredFailure,
)

__all__ = [
    "EmbeddingBackend",
    "HashEmbedder",
    "HumanReviewItem",
    "KnowledgeStore",
    "SentenceTransformerEmbedder",
    "SimilarFailureMatch",
    "StoredFailure",
    "create_embedder",
]
