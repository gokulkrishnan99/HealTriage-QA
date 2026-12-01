"""Pluggable embedding backends for local CI and production semantic retrieval."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Sequence
from typing import Protocol

import numpy as np
import numpy.typing as npt

FloatArray = npt.NDArray[np.float32]
_TOKEN_RE = re.compile(r"[a-z0-9_]+")


class EmbeddingBackend(Protocol):
    """Protocol implemented by HashEmbedder and SentenceTransformerEmbedder."""

    @property
    def dimension(self) -> int:
        """Vector dimensionality produced by this embedder."""

    @property
    def model_name(self) -> str:
        """Human-readable identifier for this embedder."""

    def embed(self, texts: Sequence[str]) -> FloatArray:
        """Embed ``texts`` into an L2-normalized ``(N, dimension)`` float32 array."""


class HashEmbedder:
    """Zero-network deterministic feature-hashing embedder for CI and unit tests.

    Combines word unigrams and character 3-grams using signed SHA-256 feature
    hashing into a fixed-dimension L2-normalized float32 vector.
    """

    def __init__(self, dimension: int = 256) -> None:
        if dimension < 16:
            raise ValueError(f"dimension must be >= 16, got {dimension}")
        self._dimension = dimension
        self._model_name = f"hash-ngram-{dimension}"

    @property
    def dimension(self) -> int:
        return self._dimension

    @property
    def model_name(self) -> str:
        return self._model_name

    def _features(self, text: str) -> list[str]:
        normalized = text.lower().strip()
        words = _TOKEN_RE.findall(normalized)
        feats: list[str] = [f"w:{w}" for w in words]
        for word in words:
            if len(word) >= 3:
                for i in range(len(word) - 2):
                    feats.append(f"c3:{word[i : i + 3]}")
        return feats or ["empty"]

    def embed(self, texts: Sequence[str]) -> FloatArray:
        """Return an L2-normalized ``(len(texts), dimension)`` float32 matrix."""
        if not texts:
            return np.zeros((0, self._dimension), dtype=np.float32)

        matrix = np.zeros((len(texts), self._dimension), dtype=np.float32)
        for row_idx, text in enumerate(texts):
            for feat in self._features(text):
                digest = hashlib.sha256(feat.encode("utf-8")).digest()
                bucket = int.from_bytes(digest[:4], "big") % self._dimension
                sign = 1.0 if (digest[4] & 1) == 0 else -1.0
                weight = 1.5 if feat.startswith("w:") else 0.7
                matrix[row_idx, bucket] += sign * weight

            norm = float(np.linalg.norm(matrix[row_idx]))
            if norm > 0.0:
                matrix[row_idx] /= norm
        return matrix


class SentenceTransformerEmbedder:
    """Optional real embedding backend powered by ``sentence-transformers``.

    Lazy-imports ``sentence_transformers`` so CI never needs PyTorch or model
    weights installed unless explicitly opted into ``--with embeddings``.
    """

    def __init__(self, model_name: str = "all-MiniLM-L6-v2") -> None:
        self._model_name = model_name
        self._model: object | None = None
        self._dimension: int | None = None

    def _ensure_loaded(self) -> object:
        if self._model is not None:
            return self._model
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError as exc:
            raise RuntimeError(
                "sentence-transformers is not installed. Run 'poetry install --with embeddings' "
                "or use HashEmbedder (default in CI)."
            ) from exc
        model = SentenceTransformer(self._model_name)
        self._model = model
        dim = model.get_sentence_embedding_dimension()
        self._dimension = int(dim) if dim is not None else 384
        return model

    @property
    def dimension(self) -> int:
        if self._dimension is None:
            self._ensure_loaded()
        assert self._dimension is not None
        return self._dimension

    @property
    def model_name(self) -> str:
        return self._model_name

    def embed(self, texts: Sequence[str]) -> FloatArray:
        """Embed texts using the loaded SentenceTransformer model."""
        model = self._ensure_loaded()
        if not texts:
            return np.zeros((0, self.dimension), dtype=np.float32)
        encoded = model.encode(list(texts), normalize_embeddings=True)  # type: ignore[attr-defined]
        return np.asarray(encoded, dtype=np.float32)


def create_embedder(
    backend: str = "hash",
    *,
    dimension: int = 256,
    model_name: str = "all-MiniLM-L6-v2",
) -> EmbeddingBackend:
    """Factory creating either the deterministic HashEmbedder or SentenceTransformerEmbedder."""
    normalized = backend.strip().lower()
    if normalized == "hash":
        return HashEmbedder(dimension=dimension)
    if normalized in {"sentence_transformers", "sentence-transformers", "st"}:
        return SentenceTransformerEmbedder(model_name=model_name)
    raise ValueError(f"Unsupported embedding backend: {backend!r}")
