"""SQLite + FAISS knowledge store and pluggable embedding backends."""

from sentinel.knowledge.embeddings import (
    EmbeddingBackend,
    HashEmbedder,
    SentenceTransformerEmbedder,
    create_embedder,
)
from sentinel.knowledge.store import KnowledgeStore, SimilarFailureMatch, StoredFailure

__all__ = [
    "EmbeddingBackend",
    "HashEmbedder",
    "KnowledgeStore",
    "SentenceTransformerEmbedder",
    "SimilarFailureMatch",
    "StoredFailure",
    "create_embedder",
]
