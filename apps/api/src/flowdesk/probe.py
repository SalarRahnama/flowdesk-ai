"""Allowlisted infrastructure diagnostics for the isolated Compose project."""

import argparse
import asyncio
import json
import time
from urllib.error import HTTPError
from urllib.request import urlopen

from redis import Redis

from .health import database_evidence
from .settings import Settings


def health(path: str) -> dict:
    started = time.monotonic()
    try:
        with urlopen(f"http://api:8000/health/{path}", timeout=5) as response:
            status = response.status
            body = json.load(response)
    except HTTPError as exc:
        status = exc.code
        body = json.load(exc)
    return {
        "status": status,
        "body": body,
        "duration_ms": round((time.monotonic() - started) * 1000),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "command",
        choices=(
            "database",
            "redis",
            "worker-health",
            "live",
            "ready",
            "enqueue",
            "job",
            "release",
        ),
    )
    parser.add_argument("job_id", nargs="?")
    parser.add_argument("value", nargs="?")
    parser.add_argument("--require-healthy", action="store_true")
    args = parser.parse_args()
    settings = Settings.from_env()
    if args.command == "database":
        result = asyncio.run(database_evidence(settings))
    elif args.command in {"live", "ready"}:
        result = health(args.command)
    elif args.command in {"redis", "worker-health"}:
        with Redis.from_url(
            str(settings.redis_url), socket_connect_timeout=1, socket_timeout=1
        ) as r:
            result = {"ping": bool(r.ping())}
            if args.command == "worker-health":
                result["heartbeat"] = bool(r.exists(f"{settings.queue_namespace}:worker-heartbeat"))
        if not all(result.values()):
            raise SystemExit(1)
    else:
        from .worker import TTL, client, job_key, parse_job, smoke

        job, mode = parse_job(
            args.job_id or "", args.value if args.command == "enqueue" else "success"
        )
        key = job_key(settings, job)
        if args.command == "enqueue":
            message = smoke.send(job, mode.value)
            result = {"message_id": message.message_id, "job_id": job}
        elif args.command == "release":
            if args.value != "graceful":
                raise SystemExit("unsupported release phase")
            client.set(f"{key}:release", args.value, ex=TTL)
            result = {"released": True}
        else:
            receipt, failure, barrier = client.mget(
                f"{key}:receipt", f"{key}:failure", f"{key}:barrier"
            )
            result = {
                "job_id": job,
                "receipt": json.loads(receipt) if receipt else None,
                "attempts": [json.loads(row) for row in client.lrange(f"{key}:attempts", 0, -1)],
                "failure": json.loads(failure) if failure else None,
                "barrier": json.loads(barrier) if barrier else None,
            }
    print(json.dumps(result, sort_keys=True))
    if args.require_healthy and result.get("status") != 200:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
