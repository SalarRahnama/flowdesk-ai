"""Download only the immutable, digest-pinned public model artifacts."""

import json
import os
import tempfile
from pathlib import Path
from urllib.request import urlopen

from flowdesk.embedding import FILES, MODEL_REPOSITORY, MODEL_REVISION, SEMANTIC, checked_artifacts

CACHE = Path(__file__).resolve().parents[1] / ".artifacts" / "model-cache" / MODEL_REVISION


def main():
    CACHE.mkdir(parents=True, exist_ok=True)
    if CACHE.is_symlink() or CACHE.parent.is_symlink():
        raise SystemExit("Unsafe model cache")
    for filename, (size, _) in FILES.items():
        target = CACHE / filename
        if target.exists():
            continue
        url = f"https://huggingface.co/{MODEL_REPOSITORY}/resolve/{MODEL_REVISION}/onnx/{filename}"
        with tempfile.NamedTemporaryFile(dir=CACHE, delete=False) as out:
            temporary = Path(out.name)
            try:
                with urlopen(url, timeout=30) as reply:
                    if not reply.geturl().startswith("https://"):
                        raise RuntimeError("Insecure model download")
                    remaining = size
                    while remaining:
                        chunk = reply.read(min(remaining, 1024 * 1024))
                        if not chunk:
                            break
                        out.write(chunk)
                        remaining -= len(chunk)
                    if reply.read(1):
                        raise RuntimeError("Unexpected artifact size")
                if out.tell() != size:
                    raise RuntimeError("Unexpected artifact size")
                out.flush()
                os.fsync(out.fileno())
                out.close()
                with temporary.open("rb") as source:
                    import hashlib

                    if hashlib.file_digest(source, "sha256").hexdigest() != FILES[filename][1]:
                        raise RuntimeError("Unexpected artifact digest")
                temporary.replace(target)
            finally:
                temporary.unlink(missing_ok=True)
    checked_artifacts(CACHE)
    print(json.dumps({"profile": SEMANTIC, "revision": MODEL_REVISION, "artifacts": FILES}))


if __name__ == "__main__":
    main()
