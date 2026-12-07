import math
from uuid import UUID

import pytest

from flowdesk.knowledge_source import (
    CHUNK_SIZE,
    DIMENSION,
    MAX_BYTES,
    PROFILE,
    DeterministicEmbedding,
    SourceError,
    chunks,
    digest,
    validate_key,
)


def test_txt_chunks_match_normalized_offsets_and_heading():
    source = "Shipping guide\r\n\r\nShip café mugs.\r".encode()
    normalized = source.decode().replace("\r\n", "\n").replace("\r", "\n")
    result = chunks(source, DeterministicEmbedding())
    assert [row.content for row in result] == ["Shipping guide", "Ship café mugs."]
    assert all(normalized[row.source_start : row.source_end] == row.content for row in result)
    assert all(row.source_heading == "Shipping guide" for row in result)
    assert all(row.checksum == digest(row.content.encode()) for row in result)
    assert result == chunks(normalized.encode(), DeterministicEmbedding())


def test_long_paragraph_splits_and_uses_fixed_finite_unit_vectors():
    source = ("a" * (CHUNK_SIZE + 2)).encode()
    result = chunks(source, DeterministicEmbedding())
    assert [(row.source_start, row.source_end) for row in result] == [(0, 512), (512, 514)]
    assert all(len(row.embedding) == DIMENSION for row in result)
    assert all(math.isclose(sum(value**2 for value in row.embedding), 1) for row in result)
    assert result == chunks(source, DeterministicEmbedding())


@pytest.mark.parametrize(
    ("content", "reason"),
    [
        (b"\xff", "invalid_utf8"),
        (b"   \n", "empty_source"),
        (b"", "empty_source"),
        (b"q" * (MAX_BYTES + 1), "source_too_large"),
        (b"Policy\x00text", "invalid_text"),
    ],
)
def test_unsupported_source_is_classified(content, reason):
    with pytest.raises(SourceError, match=reason):
        chunks(content, DeterministicEmbedding())


@pytest.mark.parametrize(
    "output", [(1.0,), (float("nan"),) * DIMENSION, (float("inf"),) * DIMENSION]
)
def test_invalid_embedding_adapter_output_is_rejected(output):
    class InvalidProvider:
        profile = PROFILE

        def embed(self, text):
            return output

    with pytest.raises(SourceError, match="incompatible_profile"):
        chunks(b"Synthetic text", InvalidProvider())


@pytest.mark.parametrize(
    "key",
    [
        "../other",
        "/other",
        "%2e%2e%2fother",
        "paths\\other",
        "00000000000000000000000000000002." + "a" * 32,
    ],
)
def test_private_blob_keys_reject_paths_and_foreign_tenant(key):
    with pytest.raises(SourceError, match="invalid_blob_key"):
        validate_key(UUID(int=1), key)
