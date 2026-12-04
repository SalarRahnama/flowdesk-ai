"""Export the current FastAPI schema and verify the tracked TypeScript contract."""

import subprocess
import sys
import tempfile
from pathlib import Path

CHECKER = Path(__file__).resolve().parents[1] / "apps/web/scripts/contract.mjs"


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="flowdesk-openapi-") as directory:
        schema = Path(directory) / "schema.json"
        with schema.open("wb") as output:
            exporter = subprocess.run(
                [sys.executable, "-m", "flowdesk.openapi"], stdout=output, check=False
            )
        if exporter.returncode != 0:
            print(f"FastAPI schema export failed (exit {exporter.returncode}).", file=sys.stderr)
            return exporter.returncode

        print("Exported current FastAPI OpenAPI schema.", flush=True)
        return subprocess.run(["node", str(CHECKER), str(schema)], check=False).returncode


if __name__ == "__main__":
    raise SystemExit(main())
