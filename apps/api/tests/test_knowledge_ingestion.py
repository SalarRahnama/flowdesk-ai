import asyncio
import hashlib
import re
from uuid import UUID

import pytest
from pydantic import ValidationError
from pypdf.errors import DependencyError

from flowdesk.knowledge_api import UploadMetadata, receive_upload, request_hash, screen_upload
from flowdesk.knowledge_limits import UploadLimits
from flowdesk.knowledge_parse import MARKDOWN, PDF, build_chunks, extract
from flowdesk.knowledge_parser import parse_char_limit
from flowdesk.knowledge_source import PROFILE, DeterministicEmbedding, SourceError, validate_key
from flowdesk.staff_security import StaffError

TXT = "txt-lf-v2"
METADATA = {
    "filename": "Policy café.md",
    "title": "Café policy",
    "scope": "shipping",
    "locale": "fr-CA",
    "effective_from": "2026-01-03T19:00:00-05:00",
}


def test_canonical_upload_binds_actor_tenant_purpose_and_normalized_metadata():
    org, actor, target = UUID(int=1), UUID(int=2), UUID(int=3)
    alternate = METADATA | {
        "title": "  Cafe\u0301 policy",
        "effective_from": "2026-01-04T00:00:00Z",
    }
    first, second = [
        UploadMetadata(**metadata).model_dump(mode="json") for metadata in (METADATA, alternate)
    ]
    original = request_hash(org, actor, None, first, "first")
    assert first == second and original == request_hash(org, actor, None, second, "first")
    assert original != request_hash(org, actor, target, second, "first")
    assert original != request_hash(org, target, None, second, "first")
    assert original != request_hash(target, actor, None, second, "first")
    assert original != request_hash(org, actor, None, second, "changed")


@pytest.mark.parametrize(
    "change",
    [
        {"filename": "../document.md"},
        {"filename": "D:\\document.md"},
        {"filename": ".hidden"},
        {"title": "Guide\u202e"},
        {"locale": "fr-ca"},
        {"effective_from": "2026-01-04T00:00:00"},
        {"effective_until": "2026-01-04T00:00:00Z"},
        {"org_id": "untrusted"},
    ],
)
def test_invalid_metadata_is_rejected(change):
    with pytest.raises(ValidationError):
        UploadMetadata(**(METADATA | change))


@pytest.mark.parametrize(
    ("blocks", "length", "status"),
    [
        ([b"abc", b"d"], [], None),
        ([b"a", b"bcd"], ["4"], None),
        ([b"a", b"bcde"], [], 413),
        ([b"a", b"bcde"], ["2"], 413),
        ([b"abc"], ["2"], 400),
        ([b"a"], ["5"], 413),
        ([], [], 422),
    ],
)
def test_actual_body_accounting_even_with_no_or_misleading_declaration(blocks, length, status):
    async def stream():
        for block in blocks:
            yield block

    if status is None:
        assert asyncio.run(receive_upload(stream(), 4, length)) == b"abcd"
    else:
        with pytest.raises(StaffError) as error:
            asyncio.run(receive_upload(stream(), 4, length))
        assert error.value.status == status


@pytest.mark.parametrize(
    ("source", "format"), [(b"text", PDF), (b"%PDF-1.4\n", TXT), (b"\x00", TXT)]
)
def test_mismatched_format_header(source, format):
    with pytest.raises(StaffError) as error:
        screen_upload(source, format)
    assert error.value.code == "invalid_document_signature"


def test_utf8_normalization_and_failures():
    assert extract(TXT, "\ufeffCafé\r\nلاج\rword".encode()) == ["Café\nلاج\nword"]
    for source, code in (
        (b"\xff", "invalid_utf8"),
        (b" \n", "empty_source"),
        (b"x" * 1_000_001, "parser_output_limit"),
    ):
        with pytest.raises(SourceError, match=code):
            extract(TXT, source)


def test_unsupported_pdf_library_feature_has_a_safe_terminal_class(monkeypatch):
    def unsupported(*_, **__):
        raise DependencyError("private parser diagnostics")

    monkeypatch.setattr("pypdf.PdfReader", unsupported)
    with pytest.raises(SourceError, match="^pdf_unsupported$"):
        extract(PDF, b"%PDF-1.4\n")


def test_stable_windows_restore_source_ranges_and_60_estimated_token_overlap():
    source = ("مرسی " + "café " * 950 + "\n\nLast note").encode()
    pages = extract(TXT, source)
    model = DeterministicEmbedding()
    actual = build_chunks(pages, TXT, model)
    assert actual == build_chunks(pages, TXT, model)
    assert len(actual) >= 3 and actual[0].source_start == 0
    for left, right in zip(actual, actual[1:], strict=False):
        overlap = pages[0][right.source_start : left.source_end]
        assert len(re.findall(r"\w+", overlap)) == 60
    for chunk in actual:
        assert chunk.content == pages[0][chunk.source_start : chunk.source_end]
        assert len(chunk.content) <= 2400
        assert hashlib.sha256(chunk.content.encode()).hexdigest() == chunk.checksum
        assert len(chunk.embedding) == 16 and sum(v**2 for v in chunk.embedding) == pytest.approx(1)


def test_markdown_preserves_structure_and_pdf_pages_have_absolute_offsets():
    pages = ["# A\n\nFirst\n\n## B\n\n- Two\n\n```\n# literal heading\n```\n"]
    model = DeterministicEmbedding()
    chunks = build_chunks(pages, MARKDOWN, model)
    assert [chunk.source_heading for chunk in chunks] == ["A", "A / B"]
    assert "# literal heading" in chunks[1].content
    chunks = build_chunks([" Page one", "", "Page three"], PDF, model)
    assert [(chunk.source_page, chunk.source_start) for chunk in chunks] == [(1, 1), (3, 13)]


@pytest.mark.parametrize("embedding", [(1.0,) * 15, (float("nan"),) * 16])
def test_incompatible_embeddings_are_rejected(embedding):
    class Fixture:
        profile = PROFILE

        def embed(self, text):
            return embedding

    with pytest.raises(SourceError, match="incompatible_profile"):
        build_chunks(["A paragraph"], TXT, Fixture())


def test_source_key_accepts_only_exact_owner():
    org = UUID(int=1)
    valid = f"{org.hex}.{UUID(int=2).hex}"
    validate_key(org, valid)
    for invalid in (valid + ".part", "../" + valid, "/" + valid, f"{UUID(int=3).hex}.{org.hex}"):
        with pytest.raises(SourceError, match="invalid_blob_key"):
            validate_key(org, invalid)


def test_deployment_limits_can_lower_budgets_but_cannot_raise_the_ceilings(monkeypatch):
    monkeypatch.setenv("FLOWDESK_KNOWLEDGE_ATTEMPTS", "2")
    monkeypatch.setenv("FLOWDESK_KNOWLEDGE_DEADLINE", "60")
    monkeypatch.setenv("FLOWDESK_KNOWLEDGE_PARSE_CHARS", "5")
    assert UploadLimits.from_env().durable()[-2:] == [2, 60]
    with pytest.raises(SourceError, match="parser_output_limit"):
        extract(TXT, b"Six chars", parse_char_limit())
    monkeypatch.setenv("FLOWDESK_KNOWLEDGE_PARSE_CHARS", "1000001")
    monkeypatch.setenv("FLOWDESK_KNOWLEDGE_ATTEMPTS", "4")
    with pytest.raises(ValueError, match="parser character limit"):
        parse_char_limit()
    with pytest.raises(ValueError, match="upload limits"):
        UploadLimits.from_env()
