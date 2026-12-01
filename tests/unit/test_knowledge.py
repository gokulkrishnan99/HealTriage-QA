"""Unit tests for pluggable embeddings and SQLite + FAISS KnowledgeStore."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from sentinel.knowledge import (
    HashEmbedder,
    KnowledgeStore,
    SentenceTransformerEmbedder,
    create_embedder,
)
from sentinel.models import (
    ElementFingerprint,
    EvidencePointer,
    ExplainabilityRecord,
    FailureCategory,
)
from sentinel.validation import PIIRedactor


def test_hash_embedder_is_deterministic_normalized_and_ranks_overlap() -> None:
    embedder = HashEmbedder(dimension=128)
    assert embedder.dimension == 128
    assert embedder.model_name == "hash-ngram-128"

    empty = embedder.embed([])
    assert empty.shape == (0, 128)

    vecs = embedder.embed(
        [
            "Timeout waiting for selector #login-button on login page",
            "Timeout waiting for selector #login-btn on login form",
            "HTTP 503 Service Unavailable from /api/orders checkout service",
        ]
    )
    assert vecs.shape == (3, 128)
    assert vecs.dtype == np.float32
    assert np.allclose(np.linalg.norm(vecs, axis=1), 1.0, atol=1e-5)

    sim_related = float(np.dot(vecs[0], vecs[1]))
    sim_unrelated = float(np.dot(vecs[0], vecs[2]))
    assert sim_related > sim_unrelated

    with pytest.raises(ValueError, match="dimension"):
        HashEmbedder(dimension=8)


def test_embedder_factory_and_sentence_transformer_optional_error() -> None:
    hash_emb = create_embedder("hash", dimension=64)
    assert isinstance(hash_emb, HashEmbedder)

    st_emb = create_embedder("sentence-transformers", model_name="all-MiniLM-L6-v2")
    assert isinstance(st_emb, SentenceTransformerEmbedder)
    assert st_emb.model_name == "all-MiniLM-L6-v2"
    with pytest.raises(RuntimeError, match="sentence-transformers is not installed"):
        _ = st_emb.dimension

    with pytest.raises(ValueError, match="Unsupported embedding backend"):
        create_embedder("unknown")


def test_knowledge_store_persists_redacts_and_retrieves_similar_failures(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "sentinel.db"
    idx_path = tmp_path / "sentinel.faiss"

    store = KnowledgeStore(
        db_path=db_path,
        index_path=idx_path,
        embedder=HashEmbedder(dimension=256),
        redactor=PIIRedactor(),
    )
    assert store.search_similar("anything") == []

    fid1 = store.record_failure(
        test_id="tests/e2e/test_login.py::test_standard_user_login",
        category=FailureCategory.LOCATOR,
        summary_text="Timeout waiting for #login-button; token=sk-ant-1234567890abcd",
        recommended_action="Heal locator for login button",
    )
    store.record_failure(
        test_id="tests/e2e/test_checkout.py::test_complete_checkout_smoke",
        category=FailureCategory.BACKEND,
        summary_text="HTTP 503 Service Unavailable on POST /api/orders for qa@example.com",
        recommended_action="Escalate backend outage",
    )

    # Reload from disk to verify SQLite + FAISS persistence across restarts
    reloaded = KnowledgeStore(db_path=db_path, index_path=idx_path)
    matches = reloaded.search_similar("Timeout waiting for #login-button", top_k=2)
    assert len(matches) >= 1
    assert matches[0].failure_id == fid1
    assert matches[0].category == FailureCategory.LOCATOR
    assert "sk-ant-1234567890abcd" not in matches[0].summary_text

    # Record and reload ExplainabilityRecord
    rec = ExplainabilityRecord(
        decision_id="dec-triage-1",
        agent_name="failure_triage",
        decision="locator",
        why="Locator timeout with 0 HTTP errors",
        evidence=[
            EvidencePointer(source="stacktrace", summary="Timeout waiting for #login-button")
        ],
        confidence=0.91,
        recommendation="Run locator healing",
        model="rules-v1",
        prompt_version="rules_only",
    )
    reloaded.record_decision(rec)
    fetched = reloaded.get_decision("dec-triage-1")
    assert fetched is not None
    assert fetched.decision == "locator"
    assert len(reloaded.list_decisions(agent_name="failure_triage")) == 1
    assert reloaded.get_decision("missing-id") is None

    # Save and retrieve ElementFingerprint + enqueue human review
    fp = ElementFingerprint(
        role="button",
        accessible_name="Login",
        text="Login",
        tag="input",
        attributes={"id": "login-button", "data-test": "login-button"},
    )
    reloaded.save_fingerprint(
        locator_key="#login-button",
        page_name="login",
        fingerprint=fp,
        dom_snapshot="<form><input id='login-button' value='Login' /> email=qa@test.io</form>",
    )
    loaded_fp = reloaded.get_fingerprint(locator_key="#login-button", page_name="login")
    assert loaded_fp is not None
    assert loaded_fp[0].role == "button"
    assert "qa@test.io" not in loaded_fp[1]
    assert reloaded.get_fingerprint(locator_key="#missing", page_name="login") is None

    rev = reloaded.enqueue_human_review(
        decision_id="dec-heal-1",
        test_id="test_login",
        original_locator="#login-button",
        proposed_locator="role=button[name='Login']",
        confidence=0.72,
        patch_text="--- a/login.py\n+++ b/login.py",
        reason="confidence 0.72 < 0.85",
    )
    reviews = reloaded.list_human_reviews()
    assert len(reviews) == 1
    assert reviews[0].review_id == rev.review_id
