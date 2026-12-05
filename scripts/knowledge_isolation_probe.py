"""Probe the real parser container using harmless resource and access checks."""

import errno
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from flowdesk.knowledge_parser import MEMORY_BYTES, OUTPUT_BYTES, limit_child, supervise
from flowdesk.knowledge_source import SourceError

assert os.getuid() == 10002
assert not any("PASSWORD" in name or "CSRF" in name or "REDIS" in name for name in os.environ)
assert {name for _, name in socket.if_nameindex()} == {"lo"}
assert not Path("/var/run/docker.sock").exists()
try:
    assert not any(Path("/var/lib/flowdesk/source").iterdir())
except PermissionError:
    pass
try:
    with socket.socket() as connection:
        connection.settimeout(1)
        connection.connect(("192.0.2.1", 443))
except OSError as error:
    assert error.errno == errno.ENETUNREACH
else:
    raise AssertionError("Unexpected external route in parser container")


def observe(source, seconds, expected):
    with tempfile.TemporaryFile() as output:
        left, right = socket.socketpair()
        with left, right:
            child = subprocess.Popen(
                [sys.executable, "-c", source],
                stdout=output,
                stderr=subprocess.DEVNULL,
                preexec_fn=limit_child,
            )
            try:
                supervise(child, left, seconds)
            except SourceError as error:
                assert error.code == expected, error.code
            else:
                assert expected is None, "Probe unexpectedly returned without a limit"
            assert child.poll() is not None
            return child.returncode, output.tell()


start = time.monotonic()
timeout, _ = observe("import time; time.sleep(3)", 0.25, "parser_timeout")
duration_ms = round((time.monotonic() - start) * 1000)
memory, _ = observe(f"data = bytearray({MEMORY_BYTES + 1})", 3, "parser_resource_limit")
output, written = observe(
    f"import os; os.write(1, b'x' * {OUTPUT_BYTES}); os.write(1, b'x')",
    3,
    "parser_resource_limit",
)
cpu, _ = observe(
    "import resource; assert resource.getrlimit(resource.RLIMIT_CPU) == (12, 14)",
    3,
    None,
)
assert duration_ms < 1500 and written == OUTPUT_BYTES
print(
    json.dumps(
        {
            "network_denied": True,
            "credentials_absent": True,
            "source_mount_absent": True,
            "timeout_exit": timeout,
            "timeout_observed_ms": duration_ms,
            "memory_exit": memory,
            "output_exit": output,
            "output_bytes": written,
            "cpu_limits_verified": cpu == 0,
        }
    )
)
