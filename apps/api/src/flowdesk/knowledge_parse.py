"""Reproducible text extraction and source references for the CP03-B profiles."""

import io
import math
import re
from dataclasses import dataclass
from itertools import islice

from .knowledge_source import (
    DIMENSION,
    MAX_CHUNK_CHARS,
    MAX_UPLOAD_BYTES,
    PROFILE,
    Chunk,
    EmbeddingProvider,
    SourceError,
    digest,
    validate_size,
)

FORMATS = {
    ".txt": ("text/plain", "txt-lf-v2"),
    ".md": ("text/markdown", "markdown-struct-v1"),
    ".pdf": ("application/pdf", "pdf-pypdf-7.2.0-v1"),
}
PARSERS = {parser: mime for mime, parser in FORMATS.values()}
PDF = FORMATS[".pdf"][1]
MARKDOWN = FORMATS[".md"][1]
CHUNKER = "structure-400-60-v1"
MAX_CHARS = 1_000_000
MAX_PAGES = 100
MAX_CHUNKS = 4096
TOKEN = re.compile(r"\w{1,6}|[^\w\s]")
HEADING = re.compile(r" {0,3}(#{1,6})[ \t]+(.+?)\s*$")
FENCE = re.compile(r" {0,3}(`{3,}|~{3,}).*$")
BLANK = re.compile(r"\n[^\S\n]*\n")
UNSAFE_PDF_KEYS = {
    "/AA",
    "/OpenAction",
    "/JavaScript",
    "/JS",
    "/Launch",
    "/EF",
    "/EmbeddedFiles",
    "/XFA",
    "/RichMedia",
    "/3D",
    "/Movie",
    "/Sound",
    "/AF",
}
UNSAFE_PDF_NAMES = {
    "/JavaScript",
    "/Launch",
    "/SubmitForm",
    "/ImportData",
    "/GoToR",
    "/GoToE",
    "/EmbeddedFile",
    "/FileAttachment",
    "/RichMedia",
    "/Movie",
    "/Sound",
    "/3D",
}
PARSE_FAILURES = {
    "invalid_utf8",
    "invalid_text",
    "empty_source",
    "source_too_large",
    "invalid_contract",
    "pdf_malformed",
    "pdf_unsupported",
    "pdf_encrypted",
    "pdf_active_content",
    "pdf_page_limit",
    "parser_output_limit",
    "parser_resource_limit",
    "parser_timeout",
}


def has_pdf_signature(source: bytes) -> bool:
    return bool(re.match(rb"%PDF-(?:1\.[0-7]|2\.0)(?:\r|\n|\s)", source[:16]))


def normalize(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if re.search(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\ud800-\udfff]", text):
        raise SourceError("invalid_text")
    return text


def screen_pdf(root) -> None:
    from pypdf.generic import ArrayObject, DictionaryObject, IndirectObject, NameObject

    pending = [root]
    seen = set()
    examined = 0
    while pending:
        examined += 1
        if examined > 100_000:
            raise SourceError("parser_resource_limit")
        item = pending.pop()
        if isinstance(item, IndirectObject):
            pointer = (item.idnum, item.generation)
            if pointer in seen:
                continue
            seen.add(pointer)
            pending.append(item.get_object())
        elif isinstance(item, DictionaryObject):
            if UNSAFE_PDF_KEYS.intersection(item):
                raise SourceError("pdf_active_content")
            pending.extend(item.values())
        elif isinstance(item, ArrayObject):
            pending.extend(item)
        elif isinstance(item, NameObject) and item in UNSAFE_PDF_NAMES:
            raise SourceError("pdf_active_content")


def pdf_pages(source: bytes, max_chars: int) -> list[str]:
    from pypdf import PdfReader
    from pypdf.errors import DependencyError, PyPdfError

    if not has_pdf_signature(source):
        raise SourceError("pdf_malformed")
    try:
        reader = PdfReader(io.BytesIO(source), strict=True)
        if reader.is_encrypted:
            raise SourceError("pdf_encrypted")
        screen_pdf(reader.trailer)
        if len(reader.pages) > MAX_PAGES:
            raise SourceError("pdf_page_limit")
        pages = []
        size = 0
        for page in reader.pages:
            text = normalize(page.extract_text().replace("\f", "\n"))
            size += len(text) + (2 if pages else 0)
            if size > max_chars:
                raise SourceError("parser_output_limit")
            pages.append(text)
        return pages
    except (MemoryError, RecursionError):
        raise SourceError("parser_resource_limit") from None
    except (DependencyError, NotImplementedError):
        raise SourceError("pdf_unsupported") from None
    except (PyPdfError, ValueError, TypeError, KeyError, IndexError, OSError, OverflowError):
        raise SourceError("pdf_malformed") from None


def extract(revision: str, source: bytes, max_chars: int = MAX_CHARS) -> list[str]:
    validate_size(source, MAX_UPLOAD_BYTES)
    if revision == PDF:
        pages = pdf_pages(source, max_chars)
    elif revision in PARSERS:
        try:
            pages = [normalize(source.decode("utf-8-sig"))]
        except UnicodeDecodeError:
            raise SourceError("invalid_utf8") from None
    else:
        raise SourceError("invalid_contract")
    if not any(page.strip() for page in pages):
        raise SourceError("empty_source")
    if sum(map(len, pages)) + 2 * (len(pages) - 1) > max_chars:
        raise SourceError("parser_output_limit")
    return pages


@dataclass(frozen=True)
class Section:
    start: int
    end: int
    heading: str | None = None


def markdown_sections(text: str):
    """Keep Markdown syntax verbatim and use ATX headings outside fenced code as boundaries."""
    at = start = 0
    headings: list[tuple[int, str]] = []
    fence = None
    for line in text.splitlines(keepends=True):
        marker = FENCE.fullmatch(line.rstrip("\n"))
        heading = HEADING.fullmatch(line.rstrip("\n")) if fence is None else None
        if marker:
            run = marker[1]
            if fence is None:
                fence = run
            elif run[0] == fence[0] and len(run) >= len(fence) and line.strip() == run:
                fence = None
        elif heading:
            if at > start:
                yield Section(start, at, " / ".join(label for _, label in headings)[:160] or None)
            level = len(heading[1])
            headings = [(depth, label) for depth, label in headings if depth < level]
            headings.append((level, heading[2].rstrip("#").strip() or heading[2]))
            start = at
        at += len(line)
    if start < len(text):
        yield Section(start, len(text), " / ".join(label for _, label in headings)[:160] or None)


def windows(text: str, section: Section):
    # Six Unicode word characters or one punctuation mark approximate one token.
    # Whitespace remains in the source slices. Excessive whitespace breaks the window.
    stream = TOKEN.finditer(text, section.start, section.end)
    tokens = list(islice(stream, 401))
    while tokens:
        start = tokens[0].start()
        stop = min(400, len(tokens))
        while tokens[stop - 1].end() > start + MAX_CHUNK_CHARS:
            stop -= 1
        if 300 < stop < len(tokens):
            blank = list(BLANK.finditer(text, tokens[299].end(), tokens[stop - 1].end()))
            if blank:
                while tokens[stop - 1].start() >= blank[-1].end():
                    stop -= 1
        yield start, tokens[stop - 1].end()
        if stop == len(tokens):
            break
        advance = stop - 60 if stop > 60 else stop
        tokens = tokens[advance:]
        tokens.extend(islice(stream, 401 - len(tokens)))


def build_chunks(pages: list[str], revision: str, provider: EmbeddingProvider) -> list[Chunk]:
    if provider.profile != PROFILE:
        raise SourceError("incompatible_profile")
    result = []
    offset = 0
    for page, text in enumerate(pages, start=1):
        sections = markdown_sections(text) if revision == MARKDOWN else [Section(0, len(text))]
        for section in sections:
            for start, end in windows(text, section):
                part = text[start:end]
                vector = provider.embed(part)
                if len(vector) != DIMENSION or not all(math.isfinite(value) for value in vector):
                    raise SourceError("incompatible_profile")
                result.append(
                    Chunk(
                        offset + start,
                        offset + end,
                        section.heading,
                        part,
                        digest(part.encode()),
                        vector,
                        page if revision == PDF else None,
                    )
                )
                if len(result) > MAX_CHUNKS:
                    raise SourceError("invalid_chunk")
        offset += len(text) + 2
    if not result:
        raise SourceError("empty_source")
    return result
