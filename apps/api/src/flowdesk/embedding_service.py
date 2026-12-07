"""A single CPU-only ONNX model behind the project's private Unix socket."""

import os
import signal
import socket
import struct
import time
from pathlib import Path

from .embedding import (
    ADDRESS,
    CONTRACT,
    MAX_PASSAGE,
    MAX_QUERY,
    MAX_SPLITS,
    SEMANTIC,
    EmbeddingError,
    checked_artifacts,
    receive,
    send,
    validate_text,
    validate_vector,
)


class Model:
    def __init__(self, root):
        import numpy as np
        import onnxruntime as ort
        import tokenizers

        if (ort.__version__, tokenizers.__version__, np.__version__) != (
            "1.26.0",
            "0.22.2",
            "2.4.4",
        ):
            raise EmbeddingError("incompatible_runtime")
        files = checked_artifacts(root)
        self.np = np
        self.tokenizer = tokenizers.Tokenizer.from_file(str(files["tokenizer.json"]))
        self.tokenizer.no_truncation()
        self.tokenizer.no_padding()
        self.pad = self.tokenizer.token_to_id("<pad>")
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        options.inter_op_num_threads = 1
        options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        options.enable_cpu_mem_arena = False
        self.session = ort.InferenceSession(
            str(files["model.onnx"]),
            options,
            providers=["CPUExecutionProvider"],
        )
        self.inputs = {item.name for item in self.session.get_inputs()}
        outputs = {item.name for item in self.session.get_outputs()}
        if (
            self.pad is None
            or self.inputs
            not in (
                {"input_ids", "attention_mask"},
                {"input_ids", "attention_mask", "token_type_ids"},
            )
            or "last_hidden_state" not in outputs
        ):
            raise EmbeddingError("incompatible_export")

    def tokens(self, text, prefix):
        return self.tokenizer.encode(prefix + text, add_special_tokens=True).ids

    def embed(self, batch):
        if not 1 <= len(batch) <= 4 or any(not 1 <= len(ids) <= 512 for ids in batch):
            raise EmbeddingError("invalid_batch")
        np = self.np
        width = max(map(len, batch))
        ids = np.full((len(batch), width), self.pad, dtype=np.int64)
        mask = np.zeros_like(ids)
        for index, row in enumerate(batch):
            ids[index, : len(row)] = row
            mask[index, : len(row)] = 1
        feed = {"input_ids": ids, "attention_mask": mask}
        if "token_type_ids" in self.inputs:
            feed["token_type_ids"] = np.zeros_like(ids)
        hidden = self.session.run(["last_hidden_state"], feed)[0]
        if hidden.shape != (len(batch), width, 384):
            raise EmbeddingError("incompatible_export")
        means = (hidden * mask[:, :, None]).sum(axis=1, dtype=np.float64) / mask.sum(1)[:, None]
        norms = np.linalg.norm(means, axis=1)
        if not np.isfinite(norms).all() or (norms == 0).any():
            raise EmbeddingError("invalid_vector")
        return [
            validate_vector(row, 384)
            for row in (means / norms[:, None]).astype(np.float32).tolist()
        ]

    def split(self, text, start=0):
        ids = self.tokens(text, CONTRACT["passage_prefix"])
        if len(ids) <= 512:
            return [(start, start + len(text), ids)]
        middle = len(text) // 2
        limit = min(len(text) - 1, middle + 65)
        boundary = next((i for i in range(middle, limit) if text[i].isspace()), middle)
        if not 0 < boundary < len(text):
            raise EmbeddingError("token_subdivision")
        return self.split(text[:boundary], start) + self.split(text[boundary:], start + boundary)

    def handle(self, request):
        if not isinstance(request, dict) or request.get("profile") != SEMANTIC:
            raise EmbeddingError("incompatible_profile")
        texts = request.get("texts")
        operation = request.get("operation")
        if operation == "probe" and texts == []:
            return True
        if not isinstance(texts, list) or not 1 <= len(texts) <= 4:
            raise EmbeddingError("invalid_batch")
        if operation == "query" and len(texts) == 1:
            ids = self.tokens(validate_text(texts[0], MAX_QUERY), CONTRACT["query_prefix"])
            if len(ids) > 512:
                raise EmbeddingError("query_token_limit")
            return self.embed([ids])[0]
        if operation != "passages":
            raise EmbeddingError("invalid_operation")
        groups = [self.split(validate_text(text, MAX_PASSAGE)) for text in texts]
        if any(len(units) > MAX_SPLITS for units in groups):
            raise EmbeddingError("invalid_units")
        rows = [ids for group in groups for _, _, ids in group]
        vectors = iter(
            vector
            for start in range(0, len(rows), 4)
            for vector in self.embed(rows[start : start + 4])
        )
        return [
            [(start, end, len(ids), next(vectors)) for start, end, ids in group] for group in groups
        ]


def serve():
    # Default SIGALRM disposition terminates even if a native inference call stops returning.
    signal.alarm(90)
    model = Model(Path("/models"))
    signal.alarm(0)
    os.umask(0o007)
    address = Path(ADDRESS)
    address.unlink(missing_ok=True)
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:
        listener.bind(ADDRESS)
        listener.listen(3)
        while True:
            peer, _ = listener.accept()
            with peer:
                _, uid, _ = struct.unpack(
                    "3i", peer.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
                )
                if uid != 10001:
                    continue
                peer.settimeout(0.25)
                try:
                    signal.alarm(7)
                    result = model.handle(receive(peer, time.monotonic() + 1))
                    send(peer, {"profile": SEMANTIC, "data": result})
                except EmbeddingError as error:
                    try:
                        send(peer, {"profile": SEMANTIC, "error": str(error)})
                    except OSError:
                        pass
                except (OSError, ValueError):
                    pass
                finally:
                    signal.alarm(0)


if __name__ == "__main__":
    serve()
