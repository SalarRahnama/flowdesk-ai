from http.cookies import SimpleCookie

import pytest
from fastapi import Response

from flowdesk.staff_api import set_cookie
from flowdesk.staff_security import StaffSettings, normalize_email


@pytest.mark.parametrize(
    "origin",
    [
        "http://staff.example.test",
        "https://staff.example.test/",
        "https://user@staff.example.test",
    ],
)
def test_unsafe_production_origin_rejected(origin):
    with pytest.raises(ValueError):
        StaffSettings("production", origin, b"\x01" * 32)


def test_production_session_cookie_attributes():
    config = StaffSettings("production", "https://staff.example.test", b"\x01" * 32)
    response = Response()
    set_cookie(response, config, config.session_cookie, "synthetic-cookie", 120)
    parsed = SimpleCookie(response.headers["set-cookie"])["__Host-flowdesk"]
    assert parsed["path"] == "/"
    assert parsed["secure"] and parsed["httponly"]
    assert parsed["samesite"] == "lax"
    assert not parsed["domain"]


def test_prelogin_proof_is_signed_bound_and_expires(monkeypatch):
    cfg = StaffSettings("test", "http://127.0.0.1:3000", b"\x01" * 32)
    monkeypatch.setattr("flowdesk.staff_security.time.time", lambda: 10_000)
    proof = cfg.prelogin()
    assert cfg.valid_prelogin(proof, proof)
    assert not cfg.valid_prelogin(None, proof)
    assert not cfg.valid_prelogin(proof, "wrong")
    assert not cfg.valid_prelogin(proof.replace("10000", "10001"), proof)
    monkeypatch.setattr("flowdesk.staff_security.time.time", lambda: 10_301)
    assert not cfg.valid_prelogin(proof, proof)


def test_staff_email_normalization_preserves_dots_and_aliases():
    assert normalize_email(" A.B+Team@Example.Test ") == "a.b+team@example.test"
    with pytest.raises(ValueError):
        normalize_email("invalid@")
