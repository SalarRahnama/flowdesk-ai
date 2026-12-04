import importlib
from uuid import uuid4

import pytest


@pytest.fixture
def worker(monkeypatch):
    monkeypatch.setenv("FLOWDESK_DB_HOST", "db")
    monkeypatch.setenv("FLOWDESK_DATABASE_PASSWORD", "synthetic-password-for-test")
    monkeypatch.setenv("FLOWDESK_REDIS_URL", "redis://redis:6379/0")
    monkeypatch.setenv("FLOWDESK_QUEUE_NAMESPACE", "flowdesk-test")
    return importlib.import_module("flowdesk.worker")


def test_worker_job_requires_a_canonical_v4_id_and_allowlisted_mode(worker):
    valid = str(uuid4())
    assert worker.parse_job(valid, "transient") == (valid, worker.Mode.TRANSIENT)
    for job, mode in (("job1", "success"), (valid.upper(), "success"), (valid, "other")):
        with pytest.raises(worker.PermanentSmokeError):
            worker.parse_job(job, mode)


def test_worker_retry_contract_is_bounded(worker):
    assert worker.smoke.options["max_retries"] == 2
    assert worker.smoke.options["throws"] == (worker.PermanentSmokeError,)
    assert 2_000 <= worker.RETRY_DELAY_MS <= worker.smoke.options["max_backoff"]
    assert worker.TTL > worker.BARRIER_SECONDS
