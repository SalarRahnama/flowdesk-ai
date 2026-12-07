"""Versioned local embedding requests and validated float32 responses."""

import hashlib
import json
import math
import os
import socket
import struct
import time
from pathlib import Path
from threading import Event
from typing import NamedTuple

from .knowledge_source import PROFILE, DeterministicEmbedding

MODEL_REPOSITORY = "intfloat/multilingual-e5-small"
MODEL_REVISION = "614241f622f53c4eeff9890bdc4f31cfecc418b3"
FILES = {
    "model.onnx": (470268510, "ca456c06b3a9505ddfd9131408916dd79290368331e7d76bb621f1cba6bc8665"),
    "tokenizer.json": (
        17082730,
        "0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39",
    ),
}
CONTRACT = {
    "version": 1,
    "provider": "onnxruntime-cpu",
    "repository": MODEL_REPOSITORY,
    "model_revision": MODEL_REVISION,
    "tokenizer_revision": MODEL_REVISION,
    "artifacts": FILES,
    "runtime": {"onnxruntime": "1.26.0", "tokenizers": "0.22.2", "numpy": "2.4.4"},
    "inference": {"provider": "CPUExecutionProvider", "threads": 2, "batch": 4},
    "dimension": 384,
    "pooling": "attention-mask-mean",
    "query_prefix": "query: ",
    "passage_prefix": "passage: ",
    "normalization": "l2-float32",
    "metric": "cosine",
    "quantization": "none-fp32",
    "max_tokens": 512,
    "subdivision": "balanced-whitespace-or-codepoint-v1",
    "license": "MIT",
}
SEMANTIC = (
    "e5-small-onnx-fp32-"
    + hashlib.sha256(
        json.dumps(CONTRACT, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()[:24]
)
MAX_QUERY = 1000
MAX_PASSAGE = 2400
MAX_SPLITS = 16
MAX_FRAME = 2 * 1024 * 1024
ADDRESS = "/var/lib/flowdesk/embedding/model.sock"


class EmbeddingError(Exception):
    """A safe local inference or validation failure."""


class Unit(NamedTuple):
    start: int
    end: int
    tokens: int
    vector: tuple[float, ...]


def validate_vector(values, dimension):
    if not isinstance(values, (tuple, list)) or len(values) != dimension:
        raise EmbeddingError("incompatible_dimension")
    if any(type(value) not in (float, int) or not math.isfinite(value) for value in values):
        raise EmbeddingError("invalid_vector")
    norm = math.hypot(*values)
    if not 0.999 <= norm <= 1.001:
        raise EmbeddingError("invalid_norm")
    return tuple(float(value) for value in values)


def validate_text(text, limit):
    if not isinstance(text, str) or not 1 <= len(text) <= limit or not text.strip():
        raise EmbeddingError("invalid_text")
    if "\x00" in text or any(0xD800 <= ord(char) <= 0xDFFF for char in text):
        raise EmbeddingError("invalid_text")
    return text


def checked_artifacts(root: Path):
    resolved = {}
    for name, (size, expected) in FILES.items():
        path = root / name
        if path.is_symlink() or not path.is_file() or path.stat().st_size != size:
            raise EmbeddingError("artifact_unavailable")
        with path.open("rb") as source:
            if hashlib.file_digest(source, "sha256").hexdigest() != expected:
                raise EmbeddingError("artifact_integrity")
        resolved[name] = path
    return resolved


def wire_read(peer, length, deadline, lost=None):
    data = bytearray()
    while len(data) < length:
        if time.monotonic() >= deadline or (lost is not None and lost.is_set()):
            raise EmbeddingError("inference_interrupted")
        try:
            block = peer.recv(min(65536, length - len(data)))
        except TimeoutError:
            continue
        if not block:
            raise EmbeddingError("provider_unavailable")
        data.extend(block)
    return bytes(data)


def receive(peer, deadline, lost=None):
    size = struct.unpack("!I", wire_read(peer, 4, deadline, lost))[0]
    if not 0 < size <= MAX_FRAME:
        raise EmbeddingError("invalid_frame")
    return json.loads(wire_read(peer, size, deadline, lost))


def send(peer, value):
    data = json.dumps(value, separators=(",", ":"), allow_nan=False).encode()
    if len(data) > MAX_FRAME:
        raise EmbeddingError("invalid_frame")
    peer.sendall(struct.pack("!I", len(data)) + data)


class SemanticClient:
    profile = SEMANTIC
    dimension = 384
    max_tokens = 512
    budget_kind = "model_tokens"

    @classmethod
    def enabled(cls):
        return os.getenv("FLOWDESK_SEMANTIC_LOCAL") == "1"

    def call(self, operation, texts, lost=None):
        if not self.enabled():
            raise EmbeddingError("provider_unavailable")
        if operation not in {"probe", "query", "passages"}:
            raise EmbeddingError("invalid_operation")
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as peer:
                peer.settimeout(0.5)
                peer.connect(ADDRESS)
                send(peer, {"profile": self.profile, "operation": operation, "texts": texts})
                value = receive(peer, time.monotonic() + 8, lost)
        except (OSError, ValueError, UnicodeError):
            raise EmbeddingError("provider_unavailable") from None
        if not isinstance(value, dict) or value.get("profile") != self.profile:
            raise EmbeddingError("incompatible_profile")
        if "error" in value:
            error = value["error"]
            raise EmbeddingError(error if error == "query_token_limit" else "provider_unavailable")
        return value.get("data")

    def ready(self):
        return self.call("probe", []) is True

    def query(self, text):
        values = self.call("query", [validate_text(text, MAX_QUERY)])
        return validate_vector(values, self.dimension)

    def passages(self, texts, lost: Event):
        if not 1 <= len(texts) <= 4:
            raise EmbeddingError("invalid_batch")
        values = self.call("passages", [validate_text(text, MAX_PASSAGE) for text in texts], lost)
        if not isinstance(values, list) or len(values) != len(texts):
            raise EmbeddingError("invalid_batch")
        result = []
        for text, units in zip(texts, values, strict=True):
            if not isinstance(units, list) or not 1 <= len(units) <= MAX_SPLITS:
                raise EmbeddingError("invalid_units")
            position, checked = 0, []
            for unit in units:
                if not isinstance(unit, list) or len(unit) != 4:
                    raise EmbeddingError("invalid_units")
                start, end, tokens, vector = unit
                if (
                    type(start) is not int
                    or type(end) is not int
                    or type(tokens) is not int
                    or start != position
                    or not start < end <= len(text)
                    or not 1 <= tokens <= 512
                ):
                    raise EmbeddingError("invalid_units")
                checked.append(Unit(start, end, tokens, validate_vector(vector, self.dimension)))
                position = end
            if position != len(text):
                raise EmbeddingError("invalid_units")
            result.append(checked)
        return result


class OfflineClient:
    profile = PROFILE
    dimension = 16
    max_tokens = None
    budget_kind = "estimated_tokens"

    def ready(self):
        return True

    def query(self, text):
        return validate_vector(DeterministicEmbedding().embed(validate_text(text, MAX_QUERY)), 16)


def provider(profile):
    if profile == PROFILE:
        return OfflineClient()
    if profile == SEMANTIC:
        return SemanticClient()
    raise EmbeddingError("incompatible_profile")
