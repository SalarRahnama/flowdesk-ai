"""Private source storage and the versioned offline TXT ingestion profile."""

import errno
import hashlib
import math
import os
import re
import stat
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol
from uuid import UUID, uuid4

MAX_BYTES = 64 * 1024
MAX_UPLOAD_BYTES = 10 * 1024 * 1024
CHUNK_SIZE = 512
MAX_CHUNK_CHARS = 2400
DIMENSION = 16
PARSER = "txt-lf-v1"
PROFILE = "offline-sha256-unit-v1"


class SourceError(Exception):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


class BlobStore(Protocol):
    def put(self, org_id: UUID, content: bytes) -> tuple[str, str]: ...

    def read(self, org_id: UUID, key: str, checksum: str) -> bytes: ...


def validate_size(content: bytes, limit: int = MAX_BYTES) -> None:
    if not content:
        raise SourceError("empty_source")
    if len(content) > limit:
        raise SourceError("source_too_large")


def digest(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def validate_key(org_id: UUID, key: str) -> None:
    if not re.fullmatch(r"[a-f0-9]{32}\.[a-f0-9]{32}", key) or key[:32] != org_id.hex:
        raise SourceError("invalid_blob_key")


class LocalBlobStore:
    """Use descriptor-relative, no-follow operations inside a dedicated Linux volume."""

    def __init__(self, root: Path, limit: int = MAX_BYTES):
        if not root.is_absolute() or len(root.parts) < 2 or ".." in root.parts:
            raise SourceError("invalid_storage_root")
        self.root = root
        self.limit = limit

    @contextmanager
    def directory(self) -> Iterator[int]:
        if os.name != "posix":
            raise SourceError("unsupported_storage_platform")
        flags = os.O_DIRECTORY | os.O_NOFOLLOW
        current = os.open("/", flags)
        try:
            for part in self.root.parts[1:]:
                child = os.open(part, flags, dir_fd=current)
                os.close(current)
                current = child
            yield current
        finally:
            os.close(current)

    def put(self, org_id: UUID, content: bytes) -> tuple[str, str]:
        validate_size(content, self.limit)
        key = f"{org_id.hex}.{uuid4().hex}"
        staging = f".{key}.part"
        checksum = digest(content)
        try:
            with self.directory() as directory:
                with os.fdopen(
                    os.open(
                        staging,
                        os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW,
                        0o600,
                        dir_fd=directory,
                    ),
                    "wb",
                ) as stream:
                    try:
                        stream.write(content)
                        stream.flush()
                        os.fsync(stream.fileno())
                        os.link(
                            staging,
                            key,
                            src_dir_fd=directory,
                            dst_dir_fd=directory,
                            follow_symlinks=False,
                        )
                    finally:
                        os.unlink(staging, dir_fd=directory)
                os.fsync(directory)
        except OSError:
            raise SourceError("storage_unavailable") from None
        self.read(org_id, key, checksum)
        return key, checksum

    def read(self, org_id: UUID, key: str, checksum: str) -> bytes:
        validate_key(org_id, key)
        try:
            with (
                self.directory() as directory,
                os.fdopen(
                    os.open(key, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory),
                    "rb",
                ) as stream,
            ):
                if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                    raise SourceError("invalid_blob_key")
                content = stream.read(self.limit + 1)
        except OSError as error:
            code = (
                "invalid_blob_key"
                if error.errno in {errno.ELOOP, errno.ENOTDIR}
                else "source_missing"
                if error.errno == errno.ENOENT and self.limit > MAX_BYTES
                else "storage_unavailable"
            )
            raise SourceError(code) from None
        if len(content) > self.limit or digest(content) != checksum:
            raise SourceError("source_integrity")
        return content

    def old_objects(self, *, minimum_age: int = 86400) -> Iterator[str]:
        """Bound each report to one directory window and consider regular files only."""
        cutoff = time.time() - minimum_age
        with self.directory() as directory, os.scandir(directory) as entries:
            for index, entry in enumerate(entries):
                if index == 512:
                    break
                if not re.fullmatch(
                    r"(?:[a-f0-9]{32}\.[a-f0-9]{32}|\.[a-f0-9]{32}\.[a-f0-9]{32}\.part)", entry.name
                ):
                    continue
                info = entry.stat(follow_symlinks=False)
                if stat.S_ISREG(info.st_mode) and info.st_mtime < cutoff:
                    yield entry.name


class EmbeddingProvider(Protocol):
    profile: str

    def embed(self, text: str) -> tuple[float, ...]: ...


class DeterministicEmbedding:
    profile = PROFILE
    provider = "offline"
    algorithm = "sha256_u16_centered"
    revision = 1
    dimension = DIMENSION
    normalization = "unit_l2"
    distance_metric = "cosine"

    def embed(self, text: str) -> tuple[float, ...]:
        if not 0 < len(text) <= MAX_CHUNK_CHARS:
            raise SourceError("invalid_chunk")
        hashed = hashlib.sha256(text.encode("utf-8")).digest()
        values = tuple(int.from_bytes(hashed[i : i + 2], "big") - 32767.5 for i in range(0, 32, 2))
        norm = math.sqrt(sum(value * value for value in values))
        return tuple(value / norm for value in values)


@dataclass(frozen=True)
class Chunk:
    source_start: int
    source_end: int
    source_heading: str | None
    content: str
    checksum: str
    embedding: tuple[float, ...]
    source_page: int | None = None


def chunks(content: bytes, provider: EmbeddingProvider) -> list[Chunk]:
    validate_size(content)
    if provider.profile != PROFILE:
        raise SourceError("incompatible_profile")
    try:
        text = content.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
    except UnicodeDecodeError:
        raise SourceError("invalid_utf8") from None
    if "\x00" in text:
        raise SourceError("invalid_text")
    result = []
    heading = text.lstrip().partition("\n")[0].strip()
    heading = heading if 0 < len(heading) <= 160 else None
    boundary = re.compile(r"\n[^\S\n]*\n|\Z")
    previous = 0
    for stop in boundary.finditer(text):
        paragraph = text[previous : stop.start()]
        first = previous + len(paragraph) - len(paragraph.lstrip())
        end = previous + len(paragraph.rstrip())
        previous = stop.end()
        for start in range(first, end, CHUNK_SIZE):
            part = text[start : min(start + CHUNK_SIZE, end)]
            vector = provider.embed(part)
            if len(vector) != DIMENSION or not all(math.isfinite(value) for value in vector):
                raise SourceError("incompatible_profile")
            result.append(
                Chunk(start, start + len(part), heading, part, digest(part.encode()), vector)
            )
            if len(result) > 4096:
                raise SourceError("invalid_chunk")
    if not result:
        raise SourceError("empty_source")
    return result
