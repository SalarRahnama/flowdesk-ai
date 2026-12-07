"""Pass one source over a private Unix socket to the disconnected parser container."""

import json
import logging
import os
import select
import socket
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from threading import Event

from .knowledge_parse import MAX_CHARS, MAX_PAGES, PARSE_FAILURES, PARSERS, extract
from .knowledge_source import MAX_UPLOAD_BYTES, SourceError

ADDRESS = "/var/lib/flowdesk/parser/parse.sock"
WALL_SECONDS = 30
WIRE_SECONDS = 70
OUTPUT_BYTES = 6 * 1024 * 1024
MEMORY_BYTES = 192 * 1024 * 1024
FORMATS = tuple(PARSERS)


def parse_char_limit() -> int:
    maximum = int(os.getenv("FLOWDESK_KNOWLEDGE_PARSE_CHARS", str(MAX_CHARS)))
    if not 1 <= maximum <= MAX_CHARS:
        raise ValueError("Invalid parser character limit")
    return maximum


def receive(peer, size, deadline, lost=None):
    data = bytearray()
    while len(data) < size:
        if lost is not None and lost.is_set():
            raise SourceError("lease_lost")
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError
        if select.select([peer], [], [], min(0.25, remaining))[0]:
            block = peer.recv(min(65536, size - len(data)))
            if not block:
                raise EOFError
            data.extend(block)
    return bytes(data)


def send_source(peer, source, deadline, lost):
    remaining = memoryview(source)
    while remaining:
        if lost.is_set():
            raise SourceError("lease_lost")
        wait = deadline - time.monotonic()
        if wait <= 0:
            raise TimeoutError
        if select.select([], [peer], [], min(0.25, wait))[1]:
            sent = peer.send(remaining[:65536])
            if not sent:
                raise EOFError
            remaining = remaining[sent:]


def parse(revision: str, source: bytes, lost: Event) -> list[str]:
    deadline = time.monotonic() + WIRE_SECONDS
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as peer:
            peer.settimeout(4)
            peer.connect(ADDRESS)
            peer.sendall(struct.pack("!BI", FORMATS.index(revision), len(source)))
            send_source(peer, source, deadline, lost)
            size = struct.unpack("!I", receive(peer, 4, deadline, lost))[0]
            if not 0 < size <= OUTPUT_BYTES:
                raise ValueError
            result = json.loads(receive(peer, size, deadline, lost))
        if isinstance(result, dict) and result.get("error") in PARSE_FAILURES:
            raise SourceError(result["error"])
        if (
            not isinstance(result, list)
            or not 1 <= len(result) <= MAX_PAGES
            or not all(isinstance(page, str) for page in result)
            or sum(map(len, result)) + 2 * (len(result) - 1) > MAX_CHARS
        ):
            raise ValueError
        return result
    except (OSError, EOFError, ValueError):
        raise SourceError("parser_unavailable") from None


def limit_child():
    import resource

    resource.setrlimit(resource.RLIMIT_AS, (MEMORY_BYTES, MEMORY_BYTES))
    resource.setrlimit(resource.RLIMIT_CPU, (12, 14))
    resource.setrlimit(resource.RLIMIT_FSIZE, (OUTPUT_BYTES, OUTPUT_BYTES))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))


def supervise(child, peer, seconds=WALL_SECONDS):
    deadline = time.monotonic() + seconds
    try:
        while child.poll() is None:
            if time.monotonic() >= deadline:
                raise SourceError("parser_timeout")
            if select.select([peer], [], [], 0.1)[0]:
                raise EOFError
        if child.returncode != 0:
            raise SourceError("parser_resource_limit")
    finally:
        if child.poll() is None:
            child.kill()
        child.wait()


def result_bytes(revision):
    logging.disable(logging.CRITICAL)
    payload: list[str] | dict[str, str]
    try:
        payload = extract(revision, sys.stdin.buffer.read(MAX_UPLOAD_BYTES + 1), parse_char_limit())
    except SourceError as error:
        payload = {"error": error.code}
    except (MemoryError, RecursionError):
        payload = {"error": "parser_resource_limit"}
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()


def one_request(peer, max_chars):
    deadline = time.monotonic() + 5
    format_id, size = struct.unpack("!BI", receive(peer, 5, deadline))
    if format_id >= len(FORMATS) or not 0 < size <= MAX_UPLOAD_BYTES:
        return
    try:
        with tempfile.TemporaryFile() as source, tempfile.TemporaryFile() as output:
            source.write(receive(peer, size, deadline))
            source.seek(0)
            with subprocess.Popen(
                [sys.executable, "-m", "flowdesk.knowledge_parser", "extract", FORMATS[format_id]],
                stdin=source,
                stdout=output,
                stderr=subprocess.DEVNULL,
                env={
                    "PYTHONPATH": "/app/src",
                    "PYTHONDONTWRITEBYTECODE": "1",
                    "FLOWDESK_KNOWLEDGE_PARSE_CHARS": str(max_chars),
                },
                preexec_fn=limit_child,
            ) as child:
                supervise(child, peer)
            output.seek(0)
            body = output.read(OUTPUT_BYTES + 1)
            if not 0 < len(body) < OUTPUT_BYTES:
                raise SourceError("parser_output_limit")
    except SourceError as error:
        body = json.dumps({"error": error.code}).encode()
    peer.sendall(struct.pack("!I", len(body)) + body)


def serve():
    max_chars = parse_char_limit()
    os.umask(0o007)
    address = Path(ADDRESS)
    address.unlink(missing_ok=True)
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:
        listener.bind(ADDRESS)
        listener.listen(3)
        while True:
            peer, _ = listener.accept()
            with peer:
                peer.settimeout(4)
                _, uid, _ = struct.unpack(
                    "3i", peer.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
                )
                if uid != 10001:
                    continue
                try:
                    one_request(peer, max_chars)
                except (OSError, EOFError, subprocess.SubprocessError):
                    continue


if __name__ == "__main__":
    if sys.argv[1:] == ["serve"]:
        serve()
    elif len(sys.argv) == 3 and sys.argv[1] == "extract" and sys.argv[2] in PARSERS:
        sys.stdout.buffer.write(result_bytes(sys.argv[2]))
    else:
        raise SystemExit(2)
