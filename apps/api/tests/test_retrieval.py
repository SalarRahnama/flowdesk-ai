import hashlib
import math
from uuid import UUID

import pytest

from flowdesk import embedding
from flowdesk.knowledge_source import PROFILE
from flowdesk.retrieval_api import select_evidence


@pytest.mark.parametrize(
    "values",
    [[], [0.0] * 16, [math.nan] * 16, [math.inf] * 16, [True] * 16, [1.0] * 16],
)
def test_invalid_embedding_vectors_are_rejected(values):
    with pytest.raises(embedding.EmbeddingError):
        embedding.validate_vector(values, 16)


def test_local_egress_deny_and_minimal_projection(monkeypatch):
    connections = []
    monkeypatch.setattr(embedding.socket, "socket", lambda *args: connections.append(args))
    with pytest.raises(embedding.EmbeddingError, match="incompatible_profile"):
        embedding.provider("https://remote.example/embed")
    monkeypatch.delenv("FLOWDESK_SEMANTIC_LOCAL", raising=False)
    with pytest.raises(embedding.EmbeddingError, match="provider_unavailable"):
        embedding.SemanticClient().query("bounded policy query")
    assert connections == []
    forwarded = []

    def call(op, texts):
        forwarded.append((op, texts))
        return [1.0, *([0.0] * 383)]

    client = embedding.SemanticClient()
    monkeypatch.setattr(client, "call", call)
    assert len(client.query("bounded policy query")) == 384
    assert forwarded == [("query", ["bounded policy query"])]


def evidence(number, score, *, conflict=None, text="word " * 36 + "last"):
    return {
        "document_id": UUID(int=number),
        "version_id": UUID(int=number),
        "evidence_id": UUID(int=number),
        "title": "Synthetic",
        "scope": "shipping",
        "locale": "en",
        "effective_from": "2026-01-01T00:00:00Z",
        "effective_until": None,
        "published_at": "2026-01-01T00:00:00Z",
        "source_page": None,
        "source_heading": None,
        "source_start": 0,
        "source_end": len(text),
        "excerpt": text,
        "checksum": hashlib.sha256(text.encode()).hexdigest(),
        "similarity": score,
        "conflict_key": conflict,
        "tokens": 37,
    }


def test_threshold_budget_and_explicit_conflict():
    first, second = evidence(1, 0.6, conflict="same"), evidence(2, 0.2, conflict="same")
    result = select_evidence([first, second], PROFILE, 0.6, 8, 100)
    assert result.status == "conflict" and result.count == 2
    assert result.budget_kind == "estimated_tokens"
    assert select_evidence([first], PROFILE, 0.6, 8, 32).status == "budget_exhausted"
    assert select_evidence([first], PROFILE, 0.61, 8, 100).status == "insufficient_relevance"
    assert select_evidence([], PROFILE, 0.61, 8, 100).status == "no_eligible_policy"


def test_overlapping_subdivision_does_not_spend_duplicate_budget():
    first, second = evidence(1, 0.8), evidence(2, 0.7)
    second["version_id"] = first["version_id"]
    result = select_evidence([first, second], embedding.SEMANTIC, 0.6, 8, 100)
    assert result.count == 1 and result.budget_used == 37
