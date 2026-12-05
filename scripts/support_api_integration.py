"""Exercise the CP02-C HTTP boundary and verify effects in isolated PostgreSQL."""

import hashlib
import json
import os
import sys
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from http.cookies import SimpleCookie
from threading import Barrier
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from uuid import uuid4

import psycopg
from redis import Redis
from sqlalchemy import text

from flowdesk.migrate import owner_engine
from flowdesk.settings import Settings
from flowdesk.staff_operator import fixture_id
from flowdesk.staff_security import PASSWORDS, token_digest

ORIGIN = sys.argv.pop()
PASSWORD = globals().get("SMOKE_PASSWORD")
ROOT = "/api/v1"
A, B = fixture_id(101), fixture_id(102)
OWNER = "flowdesk_identity_data"
SUPPORT = "flowdesk_support"
PAYLOAD = {
    "email": "ambiguous@shop-a.example",
    "order_number": "SIM-1001",
    "subject": "Synthetic delayed inquiry",
    "message": "Can you check this delayed parcel?",
}


def ticket(number):
    return f"/tickets/{fixture_id(number)}"


class HTTP:
    def __init__(self):
        self.cookies = {}
        self.csrf = None

    def call(
        self,
        method,
        path,
        body=None,
        *,
        direct=False,
        origin=ORIGIN,
        proof=True,
        match=None,
        key=None,
        discard=False,
    ):
        headers = {} if origin is None else {"Origin": origin}
        if self.cookies:
            headers["Cookie"] = "; ".join(f"{name}={value}" for name, value in self.cookies.items())
        if proof and self.csrf:
            headers["X-CSRF-Token"] = self.csrf if proof is True else proof
        if match is not None:
            headers["If-Match"] = match
        if key is not None:
            headers["Idempotency-Key"] = str(key)
        if body is not None:
            headers["Content-Type"] = "application/json"
            body = body if isinstance(body, bytes) else json.dumps(body).encode()
        host = "http://api:8000" if direct else "http://web:3000"
        request = Request(host + ROOT + path, data=body, headers=headers, method=method)
        try:
            response = urlopen(request, timeout=9)
        except HTTPError as exc:
            response = exc
        with response:
            if not discard:
                for line in response.headers.get_all("Set-Cookie", []):
                    for name, value in SimpleCookie(line).items():
                        self.cookies[name] = value.value
                raw = response.read()
            else:
                raw = b""
            try:
                payload = json.loads(raw) if raw else None
            except json.JSONDecodeError:
                raise AssertionError(
                    f"Expected a JSON body from {method} {path.split('?')[0]}, "
                    f"received HTTP {response.status}"
                ) from None
            return response.status, payload, response.headers


class SupportAPI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cfg = Settings.from_env()
        if os.environ.get("FLOWDESK_AUTH_MODE") != "test" or "-cp01-" not in cfg.queue_namespace:
            raise RuntimeError("support API tests require the owned smoke project")
        assert PASSWORD
        cls.engine = owner_engine()
        cls.redis = Redis.from_url(str(cfg.redis_url), socket_timeout=1)
        cls.namespace = cfg.queue_namespace
        cls.runtime_options = cfg.db_options()

    @contextmanager
    def owner(self):
        with self.engine.begin() as conn:
            conn.execute(text("SET LOCAL ROLE flowdesk_schema_owner"))
            yield conn

    def clear_intake_limits(self):
        keys = list(self.redis.scan_iter(f"{self.namespace}:intake:*"))
        if keys:
            self.redis.delete(*keys)

    def setUp(self):
        self.clear_intake_limits()
        login = list(self.redis.scan_iter(f"{self.namespace}:login:*"))
        if login:
            self.redis.delete(*login)

    def login(self, name="admin-a"):
        browser = HTTP()
        browser.csrf = self.expect(browser.call("GET", "/auth/csrf"), 200)["csrf_token"]
        browser.csrf = self.expect(
            browser.call(
                "POST",
                "/auth/login",
                {
                    "email": f"{name}@flowdesk.test",
                    "password": PASSWORD,
                },
            ),
            200,
        )["csrf_token"]
        return browser

    def expect(self, response, status):
        actual, body, headers = response
        self.assertEqual(
            actual,
            status,
            f"HTTP {actual} instead of {status}, error code "
            f"{(body or {}).get('error', {}).get('code')}",
        )
        self.assertEqual(headers.get("Cache-Control"), "no-store")
        self.assertTrue(headers.get("X-Request-ID"))
        if status >= 400:
            self.assertEqual(set(body), {"error"})
            self.assertEqual(set(body["error"]), {"code", "message", "request_id"})
            self.assertEqual(body["error"]["request_id"], headers["X-Request-ID"])
        return body

    def public(self, key, data=PAYLOAD, org="shop-a", **kw):
        browser = kw.pop("browser", HTTP())
        return browser.call("POST", f"/intake/{org}", data, key=key, **kw)

    def staff(self, browser, method, path, body=None, *, org="shop-a", **kw):
        return browser.call(method, f"/orgs/{org}{path}", body, **kw)

    def sql(self, query, **params):
        with self.owner() as conn:
            result = conn.execute(text(query), params)
            return result.all() if result.returns_rows else None

    def wait_for_lock(self, owner_pid, pending, locktype):
        end = time.monotonic() + 2.5
        while time.monotonic() < end and not pending.done():
            if self.sql(
                """SELECT EXISTS(SELECT 1 FROM pg_locks WHERE NOT granted
                   AND locktype=:locktype AND :pid=ANY(pg_blocking_pids(pid)))""",
                pid=owner_pid,
                locktype=locktype,
            )[0][0]:
                return
            time.sleep(0.01)
        self.fail(f"Expected a blocked {locktype} lock at the effect boundary")

    def by_key(self, key):
        return self.sql(
            f"""
            SELECT t.org_id, t.id, t.status, t.revision, t.customer_id, t.assignee_id, m.body,
              m.author_id, m.claimed_contact, m.claimed_order_number,
              (SELECT count(*) FROM {SUPPORT}.ticket_messages p
               WHERE (p.org_id, p.ticket_id)=(t.org_id,t.id)) AS messages,
              (SELECT count(*) FROM {SUPPORT}.ticket_events e
               WHERE (e.org_id,e.ticket_id)=(t.org_id,t.id)) AS events
            FROM {SUPPORT}.ticket_messages m JOIN {SUPPORT}.tickets t
              ON (t.org_id,t.id)=(m.org_id,m.ticket_id)
            WHERE m.ingest_key=:key ORDER BY t.org_id
        """,
            key=hashlib.sha256(str(key).encode()).hexdigest(),
        )

    def counts(self, ticket_id, org=A):
        return tuple(
            self.sql(
                f"""
            SELECT status, priority, assignee_id, revision,
              (SELECT count(*) FROM {SUPPORT}.ticket_messages WHERE org_id=:org AND ticket_id=t.id),
              (SELECT count(*) FROM {SUPPORT}.internal_notes WHERE org_id=:org AND ticket_id=t.id),
              (SELECT count(*) FROM {SUPPORT}.ticket_events WHERE org_id=:org AND ticket_id=t.id)
            FROM {SUPPORT}.tickets t WHERE org_id=:org AND id=:ticket
        """,
                org=org,
                ticket=ticket_id,
            )[0]
        )

    def test_submit_only_input_and_no_customer_disclosure(self):
        previously_signed_in = self.login()
        session_count = f"SELECT count(*) FROM {OWNER}.sessions"
        before = self.sql(session_count)
        for contact, order, direct in (
            ("customer-02@shop-a.example", "SIM-1002", False),
            ("missing@shop-a.example", "SIM-9999", True),
            ("ambiguous@shop-a.example", "SIM-1001", False),
        ):
            key = uuid4()
            body = PAYLOAD | {
                "email": contact,
                "order_number": order,
                "message": "<script>inert</script>",
            }
            response = self.public(
                key,
                body,
                direct=direct,
                origin=None,
                browser=previously_signed_in if not direct else HTTP(),
            )
            self.assertEqual(self.expect(response, 200), {"status": "accepted"})
            self.assertIsNone(response[2].get("Set-Cookie"))
            (row,) = self.by_key(key)
            self.assertEqual(
                tuple(row)[2:], ("open", 1, None, None, body["message"], None, contact, order, 1, 1)
            )
        self.assertEqual(self.sql(session_count), before)
        for invalid in (
            PAYLOAD | {"org_id": str(B)},
            PAYLOAD | {"verified": True},
            PAYLOAD | {"customer_id": str(fixture_id(1000))},
            PAYLOAD | {"status": "closed"},
            PAYLOAD | {"assignee_id": str(fixture_id(302))},
            PAYLOAD | {"message": "   "},
            PAYLOAD | {"email": "invalid"},
            b'{"email":',
        ):
            self.expect(self.public(uuid4(), invalid), 422)
        self.expect(self.public(uuid4(), b" " * 4097), 413)
        self.expect(self.public(uuid4(), b" " * 4097, direct=True), 413)
        self.expect(self.public(uuid4(), org="unknown-shop"), 404)
        self.expect(self.public(uuid4(), origin="https://foreign.example"), 403)
        self.expect(self.public("not-a-key"), 422)
        self.expect(HTTP().call("GET", "/intake/shop-a"), 404)
        self.expect(self.staff(HTTP(), "GET", "/orders"), 401)
        self.expect(self.staff(HTTP(), "GET", ticket(3000) + "/notes"), 401)

    def test_replay_conflict_separate_org_and_lost_response(self):
        key = uuid4()
        original = PAYLOAD | {"subject": "État de livraison"}
        self.expect(self.public(key, original, discard=True), 200)
        initial = self.by_key(key)
        self.assertEqual(len(initial), 1)
        equivalent = original | {
            "subject": " E\u0301tat de livraison ",
            "order_number": "sim-1001",
            "email": "AMBIGUOUS@shop-a.example",
        }
        self.assertEqual(self.expect(self.public(key, equivalent), 200), {"status": "accepted"})
        self.assertEqual(self.by_key(key), initial)
        self.expect(self.public(key, original | {"message": "Different claim"}), 409)
        self.expect(self.public(key, original, org="shop-b"), 200)
        self.assertEqual([row.org_id for row in self.by_key(key)], [A, B])
        self.sql(f"UPDATE {OWNER}.organizations SET intake_enabled=false WHERE id=:org", org=A)
        try:
            self.expect(self.public(key, original), 404)
            self.expect(self.public(uuid4()), 404)
        finally:
            self.sql(f"UPDATE {OWNER}.organizations SET intake_enabled=true WHERE id=:org", org=A)
        self.assertEqual(self.by_key(key)[0], initial[0])

    def test_concurrent_replay_and_atomic_rollback(self):
        key = uuid4()
        ready = Barrier(4, timeout=5)

        def replay(_):
            ready.wait()
            return self.public(key)

        with ThreadPoolExecutor(4) as pool:
            for result in pool.map(replay, range(4)):
                self.expect(result, 200)
        (row,) = self.by_key(key)
        self.assertEqual((row.messages, row.events), (1, 1))

        # Reject the final event insert after the two preceding writes.
        self.sql(f"""CREATE FUNCTION {SUPPORT}.cp02c_test_reject_event() RETURNS trigger
            LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'synthetic rollback'; END $$""")
        self.sql(f"""CREATE TRIGGER cp02c_test_reject_event AFTER INSERT ON {SUPPORT}.ticket_events
            FOR EACH ROW EXECUTE FUNCTION {SUPPORT}.cp02c_test_reject_event()""")
        counts = f"""SELECT (SELECT count(*) FROM {SUPPORT}.tickets),
            (SELECT count(*) FROM {SUPPORT}.ticket_messages),
            (SELECT count(*) FROM {SUPPORT}.ticket_events)"""
        before = self.sql(counts)
        retry = uuid4()
        try:
            self.expect(self.public(retry), 503)
            actor = self.login()
            self.expect(self.staff(actor, "POST", "/tickets", {"subject": "Rollback"}), 503)
            path = ticket(3000)
            tag = self.staff(actor, "GET", path)[2]["ETag"]
            current = self.counts(fixture_id(3000))
            self.expect(self.staff(actor, "PATCH", path, {"status": "open"}, match=tag), 503)
            self.assertEqual(self.counts(fixture_id(3000)), current)
            self.assertEqual(self.by_key(retry), [])
            self.assertEqual(self.sql(counts), before)
        finally:
            self.sql(f"DROP TRIGGER cp02c_test_reject_event ON {SUPPORT}.ticket_events")
            self.sql(f"DROP FUNCTION {SUPPORT}.cp02c_test_reject_event()")
        self.expect(self.public(retry), 200)
        (row,) = self.by_key(retry)
        self.assertEqual((row.messages, row.events), (1, 1))

    def test_database_intake_role_and_runtime_write_grants(self):
        flags = self.sql("""SELECT rolcanlogin, rolsuper, rolbypassrls FROM pg_roles
            WHERE rolname='flowdesk_intake'""")
        self.assertEqual(flags, [(False, False, False)])
        private = (
            f"{OWNER}.users",
            f"{OWNER}.sessions",
            f"{SUPPORT}.customers",
            f"{SUPPORT}.orders",
            f"{SUPPORT}.internal_notes",
        )
        for table in private:
            granted = self.sql(
                "SELECT has_any_column_privilege('flowdesk_intake',:table,'SELECT')", table=table
            )
            self.assertEqual(granted, [(False,)])
        with psycopg.connect(**self.runtime_options) as conn:
            conn.execute("SELECT set_config('flowdesk.org_id',%s,true)", (str(A),))
            for insert, params in (
                ("tickets (org_id,id,subject) VALUES (%s,%s,'Cross-tenant')", (B, uuid4())),
                (
                    "internal_notes (org_id,id,ticket_id,author_id,body) "
                    "VALUES (%s,%s,%s,%s,'note')",
                    (B, uuid4(), fixture_id(3000), fixture_id(301)),
                ),
                (
                    "ticket_messages (org_id,id,ticket_id,author_id,direction,source,body) "
                    "VALUES (%s,%s,%s,%s,'outbound','staff_local','message')",
                    (B, uuid4(), fixture_id(3000), fixture_id(301)),
                ),
            ):
                with (
                    self.assertRaises(psycopg.errors.InsufficientPrivilege) as denied,
                    conn.transaction(),
                ):
                    conn.execute(f"INSERT INTO {SUPPORT}.{insert}", params)
                self.assertIn("row-level security", denied.exception.diag.message_primary)
            with self.assertRaises(psycopg.errors.InsufficientPrivilege), conn.transaction():
                conn.execute(f"SELECT ingest_key,request_digest FROM {SUPPORT}.ticket_messages")
            response = conn.execute(
                f"""SELECT {SUPPORT}.submit_intake(
                'shop-b',%s,%s,%s,%s,%s,'Binding probe','Synthetic body',NULL,
                'probe@shop-b.example',NULL)""",
                (
                    hashlib.sha256(str(uuid4()).encode()).hexdigest(),
                    bytes(32),
                    uuid4(),
                    uuid4(),
                    uuid4(),
                ),
            )
            self.assertEqual(response.fetchone(), ("accepted",))
            self.assertEqual(conn.execute("SELECT flowdesk_api.bound_org()").fetchone(), (A,))
            failed = uuid4()
            with self.assertRaises(psycopg.errors.NotNullViolation), conn.transaction():
                conn.execute(
                    f"""SELECT {SUPPORT}.submit_intake(
                        'shop-b',%s,%s,%s,%s,%s,NULL,'Synthetic body',NULL,
                        'probe@shop-b.example',NULL)""",
                    (hashlib.sha256(failed.bytes).hexdigest(), bytes(32), failed, uuid4(), uuid4()),
                )
            self.assertEqual(conn.execute("SELECT flowdesk_api.bound_org()").fetchone(), (A,))
            conn.rollback()  # Verify the prior binding without retaining seed data.
        self.assertEqual(self.sql(f"SELECT id FROM {SUPPORT}.tickets WHERE id=:id", id=failed), [])

    def test_public_limits_and_proxy_error_boundary(self):
        key = uuid4()
        for _ in range(20):
            self.expect(self.public(key), 200)
        limited = self.public(key)
        self.expect(limited, 429)
        self.assertIn(int(limited[2]["Retry-After"]), range(1, 61))
        (row,) = self.by_key(key)
        self.assertEqual((row.messages, row.events), (1, 1))
        self.clear_intake_limits()
        for index in range(120):
            self.expect(self.public(uuid4(), org=f"fake-{index}", direct=True), 404)
        self.expect(self.public(uuid4(), org="fake-overflow", direct=True), 429)
        self.assertEqual(
            list(self.redis.scan_iter(f"{self.namespace}:intake:*")),
            [f"{self.namespace}:intake:unknown".encode()],
        )
        self.expect(self.public(key), 200)
        self.redis.set(f"{self.namespace}:intake:all", 120, ex=60)
        self.expect(self.public(uuid4()), 429)
        self.expect(HTTP().call("POST", "/auth/session", {}), 404)
        self.expect(
            HTTP().call("GET", "/orgs/shop-a/tickets?upstream=https://foreign.example"), 400
        )
        self.expect(HTTP().call("GET", "/orgs/shop-a/tickets?limit=1&limit=2"), 400)

    def test_customer_order_and_exact_money(self):
        a = self.login()
        b = self.login("admin-b")
        for actor, org, currency in ((a, "shop-a", "USD"), (b, "shop-b", "EUR")):
            results = self.expect(
                self.staff(actor, "GET", "/orders?order_number=sim-1001", org=org), 200
            )
            (order,) = results["items"]
            self.assertEqual((order["currency"], order["evidence"]), (currency, "internal_only"))
            detail = self.expect(self.staff(actor, "GET", f"/orders/{order['id']}", org=org), 200)
            self.assertEqual(detail["fulfillments"][0]["status"], "delayed")
            self.assertEqual(len(detail["items"]), 2)
        found = self.expect(
            self.staff(a, "GET", "/customers?email=AMBIGUOUS%40shop-a.example"), 200
        )
        self.assertEqual(len(found["items"]), 2)
        self.assertTrue(all("contact_email" not in row for row in found["items"]))
        amount = 9007199254740993
        self.sql(
            f"UPDATE {SUPPORT}.orders SET total_minor=:amount WHERE org_id=:org AND id=:id",
            amount=amount,
            org=A,
            id=fixture_id(2001),
        )
        self.sql(
            f"UPDATE {SUPPORT}.order_items SET unit_minor=:amount "
            "WHERE org_id=:org AND order_id=:id AND line_number=1",
            amount=10_000_000_000,
            org=A,
            id=fixture_id(2001),
        )
        detail = self.expect(self.staff(a, "GET", f"/orders/{fixture_id(2001)}", direct=True), 200)
        self.assertEqual(detail["total_minor"], str(amount))
        self.assertEqual(detail["items"][0]["unit_minor"], "10000000000")
        self.assertTrue(detail["created_at"].endswith(("Z", "+00:00")))
        self.expect(self.staff(a, "GET", f"/orders/{fixture_id(2900)}"), 404)
        self.expect(self.staff(a, "GET", f"/customers/{fixture_id(1900)}"), 404)

    def test_ticket_conditions_and_concurrent_writers(self):
        a = self.login()
        results = self.staff(
            a,
            "POST",
            "/tickets",
            {"subject": "Synthetic staff-created", "customer_id": str(fixture_id(1000))},
        )
        created = self.expect(results, 201)
        path = f"/tickets/{created['id']}"
        tag = results[2]["ETag"]
        self.assertEqual(results[2]["Location"], f"{ROOT}/orgs/shop-a{path}")
        self.expect(
            self.staff(
                a, "POST", "/tickets", {"subject": "Foreign", "customer_id": str(fixture_id(1900))}
            ),
            404,
        )
        self.expect(self.staff(a, "PATCH", path, {"status": "pending"}), 428)
        self.expect(self.staff(a, "PATCH", path, {"status": "pending"}, match="*"), 400)
        no_op = self.staff(a, "PATCH", path, {"status": "open"}, match=tag)
        self.assertEqual(self.expect(no_op, 200)["revision"], 1)
        self.assertEqual(no_op[2]["ETag"], tag)
        for invalid in (304, 305):
            self.expect(
                self.staff(
                    a,
                    "POST",
                    path + "/assignments",
                    {"assignee_id": str(fixture_id(invalid))},
                    match=tag,
                ),
                422,
            )
        # This membership exists solely in B and cannot be assigned to A.
        self.sql(
            f"INSERT INTO {OWNER}.organization_memberships (org_id,id,user_id,role,status) "
            "VALUES (:org,:member,:actor,'support','active')",
            org=B,
            member=fixture_id(399),
            actor=fixture_id(207),
        )
        self.expect(
            self.staff(
                a, "POST", path + "/assignments", {"assignee_id": str(fixture_id(399))}, match=tag
            ),
            422,
        )
        ready = Barrier(2, timeout=5)

        def assign(member):
            ready.wait()
            return self.staff(
                a,
                "POST",
                path + "/assignments",
                {"assignee_id": str(fixture_id(member))},
                match=tag,
            )

        with ThreadPoolExecutor(2) as pool:
            racing = list(pool.map(assign, (301, 302)))
        self.assertEqual(sorted(result[0] for result in racing), [200, 412])
        tag = next(result[2]["ETag"] for result in racing if result[0] == 200)
        self.expect(
            self.staff(a, "POST", path + "/assignments", {"assignee_id": None}, match=tag), 200
        )
        self.expect(self.staff(a, "PATCH", path, {"priority": "high"}, match=tag), 412)
        current = self.staff(a, "GET", path)
        for edit in ({"priority": "high"}, {"status": "closed"}):
            current = self.staff(a, "PATCH", path, edit, match=current[2]["ETag"])
            self.expect(current, 200)
        self.expect(
            self.staff(a, "PATCH", path, {"status": "pending"}, match=current[2]["ETag"]), 422
        )
        reopened = self.staff(a, "PATCH", path, {"status": "open"}, match=current[2]["ETag"])
        self.expect(reopened, 200)
        self.assertEqual(self.counts(created["id"]), ("open", "high", None, 6, 0, 0, 6))

    def test_ticket_etag_covers_owner_edit_at_same_revision_during_lock_wait(self):
        actor = self.login()
        created = self.expect(
            self.staff(actor, "POST", "/tickets", {"subject": "Original snapshot"}), 201
        )
        path = f"/tickets/{created['id']}"
        tag = self.staff(actor, "GET", path)[2]["ETag"]
        with ThreadPoolExecutor(1) as pool:
            with self.owner() as conn:
                conn.execute(
                    text(
                        f"UPDATE {SUPPORT}.tickets SET subject='Owner changed snapshot' "
                        "WHERE org_id=:org AND id=:id"
                    ),
                    {"org": A, "id": created["id"]},
                )
                pending = pool.submit(
                    self.staff, actor, "PATCH", path, {"status": "pending"}, match=tag
                )
                self.wait_for_lock(
                    conn.scalar(text("SELECT pg_backend_pid()")), pending, "transactionid"
                )
            self.expect(pending.result(timeout=7), 412)
        self.assertEqual(self.counts(created["id"]), ("open", "normal", None, 1, 0, 0, 1))
        current = self.staff(actor, "GET", path)
        self.assertEqual(self.expect(current, 200)["subject"], "Owner changed snapshot")
        self.assertNotEqual(current[2]["ETag"], tag)

    def test_login_rechecks_password_and_account_status_after_real_row_lock_wait(self):
        user = fixture_id(202)
        (prior,) = self.sql(f"SELECT password_hash FROM {OWNER}.users WHERE id=:id", id=user)[0]
        changed = PASSWORDS.hash(uuid4().hex)
        count = f"SELECT count(*) FROM {OWNER}.sessions WHERE user_id=:id"
        baseline = self.sql(count, id=user)
        for field, value, restore in (
            ("password_hash", changed, prior),
            ("status", "disabled", "active"),
        ):
            with self.subTest(field=field):
                guest = HTTP()
                guest.csrf = self.expect(guest.call("GET", "/auth/csrf"), 200)["csrf_token"]
                update = f"UPDATE {OWNER}.users SET {field}=:value WHERE id=:id"
                try:
                    with ThreadPoolExecutor(1) as pool:
                        with self.owner() as conn:
                            conn.execute(text(update), {"value": value, "id": user})
                            pending = pool.submit(
                                guest.call,
                                "POST",
                                "/auth/login",
                                {
                                    "email": "agent-a@flowdesk.test",
                                    "password": PASSWORD,
                                },
                            )
                            self.wait_for_lock(
                                conn.scalar(text("SELECT pg_backend_pid()")),
                                pending,
                                "transactionid",
                            )
                        self.expect(pending.result(timeout=7), 401)
                    self.assertNotIn("flowdesk_dev", guest.cookies)
                    self.assertEqual(self.sql(count, id=user), baseline)
                finally:
                    self.sql(update, value=restore, id=user)

    def test_membership_dispatch_waits_for_session_revocation(self):
        admin = self.login()
        path = f"/memberships/{fixture_id(302)}"
        before = self.expect(self.staff(admin, "GET", path), 200)
        digest = token_digest(admin.cookies["flowdesk_dev"])
        change = {
            "role": before["role"],
            "grants": before["grants"],
            "status": "revoked",
            "permission_revision": before["permission_revision"],
        }
        with ThreadPoolExecutor(1) as pool:
            with self.owner() as conn:
                conn.execute(
                    text(
                        f"UPDATE {OWNER}.sessions SET revoked_at=clock_timestamp() "
                        "WHERE token_digest=:digest"
                    ),
                    {"digest": digest},
                )
                pending = pool.submit(self.staff, admin, "PATCH", path, change)
                self.wait_for_lock(
                    conn.scalar(text("SELECT pg_backend_pid()")), pending, "transactionid"
                )
            self.expect(pending.result(timeout=7), 403)
        self.assertEqual(self.expect(self.staff(self.login(), "GET", path), 200), before)

    def test_append_non_idempotent_and_private_notes(self):
        actor = self.login("agent-a")
        t = self.expect(
            self.staff(actor, "POST", "/tickets", {"subject": "Append-only probe"}), 201
        )
        path = f"/tickets/{t['id']}"
        for suffix, message in (("messages", "Local-only reply"), ("notes", "Private note")):
            first, second = [
                self.expect(self.staff(actor, "POST", f"{path}/{suffix}", {"body": message}), 201)
                for _ in range(2)
            ]
            self.assertNotEqual(first["id"], second["id"])
            self.assertEqual(first["author_id"], str(fixture_id(302)))
            if suffix == "messages":
                self.assertEqual(first["delivery"], "not_attempted")
            listed = self.expect(self.staff(actor, "GET", f"{path}/{suffix}?limit=1"), 200)
            cursor = urlencode({"cursor": listed["next_cursor"], "limit": 1})
            following = self.expect(self.staff(actor, "GET", f"{path}/{suffix}?{cursor}"), 200)
            self.assertNotEqual(listed["items"][0]["id"], following["items"][0]["id"])
        messages = self.expect(self.staff(actor, "GET", path + "/messages"), 200)
        self.assertEqual({row["body"] for row in messages["items"]}, {"Local-only reply"})
        b = self.login("admin-b")
        self.expect(
            self.staff(b, "POST", path + "/notes", {"body": "Cross tenant"}, org="shop-b"), 404
        )
        self.expect(self.staff(b, "GET", path + "/notes", org="shop-b"), 404)
        self.assertEqual(self.counts(t["id"]), ("open", "normal", None, 1, 2, 2, 1))

    def test_staff_route_capability_matrix(self):
        a = self.login()
        b = self.login("admin-b")
        t = ticket(3000)
        etag = self.staff(a, "GET", t)[2]["ETag"]
        routes = (
            ("GET", "/tickets", None),
            ("POST", "/tickets", {"subject": "Matrix probe"}),
            ("GET", t, None),
            ("PATCH", t, {"status": "closed"}),
            ("POST", t + "/assignments", {"assignee_id": None}),
            ("GET", t + "/messages", None),
            ("POST", t + "/messages", {"body": "Matrix reply"}),
            ("GET", t + "/notes", None),
            ("POST", t + "/notes", {"body": "Matrix note"}),
            ("GET", t + "/events", None),
            ("GET", "/customers", None),
            ("GET", f"/customers/{fixture_id(1000)}", None),
            ("GET", "/orders", None),
            ("GET", f"/orders/{fixture_id(2000)}", None),
        )
        invalid = HTTP()
        invalid.cookies["flowdesk_dev"] = "invalid"

        def all_routes(actor, status, org="shop-a"):
            for method, path, body in routes:
                with self.subTest(method=method, path=path, expected=status):
                    self.expect(self.staff(actor, method, path, body, org=org, match=etag), status)

        all_routes(HTTP(), 401)
        all_routes(invalid, 401)
        all_routes(b, 404)
        org_filter = "WHERE org_id=:org AND id=:id"
        member = f"{OWNER}.organization_memberships"
        admin = {"org": A, "id": fixture_id(301)}
        for update, restore, params, status in (
            (
                f"UPDATE {member} SET support_enabled=false {org_filter}",
                f"UPDATE {member} SET support_enabled=true {org_filter}",
                admin,
                403,
            ),
            (
                f"UPDATE {member} SET status='revoked' {org_filter}",
                f"UPDATE {member} SET status='active' {org_filter}",
                admin,
                404,
            ),
            (
                f"UPDATE {OWNER}.users SET status='disabled' WHERE id=:id",
                f"UPDATE {OWNER}.users SET status='active' WHERE id=:id",
                {"id": fixture_id(201)},
                401,
            ),
            (
                f"UPDATE {OWNER}.organizations SET status='suspended' WHERE id=:id",
                f"UPDATE {OWNER}.organizations SET status='active' WHERE id=:id",
                {"id": A},
                404,
            ),
        ):
            self.sql(update, **params)
            try:
                all_routes(a, status)
                if "organizations" in update:
                    self.expect(self.public(uuid4()), 404)
            finally:
                self.sql(restore, **params)
            if "users" in update:
                # Account disablement revokes the existing session permanently.
                a = self.login()

        digest = token_digest(a.cookies["flowdesk_dev"])
        self.sql(
            f"""UPDATE {OWNER}.sessions SET issued_at=now()-INTERVAL '3 hours',
                 last_activity_at=now()-INTERVAL '2 hours', idle_expires_at=now()-INTERVAL '1 hour'
                 WHERE token_digest=:digest""",
            digest=digest,
        )
        all_routes(a, 401)
        a = self.login()
        self.sql(
            f"UPDATE {member} SET permission_revision=permission_revision+1 {org_filter}", **admin
        )
        for method, path, body in routes:
            # A fresh transaction resolves the new permission revision from current DB state.
            if method == "GET":
                self.expect(self.staff(a, method, path, body), 200)
        local = self.expect(self.staff(b, "GET", t, org="shop-b"), 200)
        self.assertTrue(local["subject"].endswith("[B]"))
        for suffix in ("", "/notes", "/messages", "/events"):
            self.expect(self.staff(a, "GET", ticket(3900) + suffix), 404)
        ordinary = self.login("agent-a")
        self.expect(
            self.staff(ordinary, "POST", t + "/assignments", {"assignee_id": None}, match=etag), 403
        )

    def test_all_staff_mutations_csrf_and_late_authority(self):
        actor = self.login()
        t = ticket(3000)
        tag = self.staff(actor, "GET", t)[2]["ETag"]
        actions = (
            ("POST", "/tickets", {"subject": "Fence probe"}),
            ("POST", t + "/messages", {"body": "Fence reply"}),
            ("POST", t + "/notes", {"body": "Fence note"}),
            ("PATCH", t, {"status": "open"}),
            ("POST", t + "/assignments", {"assignee_id": str(fixture_id(302))}),
        )
        baseline = self.counts(fixture_id(3000))
        total = self.sql(f"SELECT count(*) FROM {SUPPORT}.tickets WHERE org_id=:org", org=A)
        for method, path, body in actions:
            with self.subTest(path=path, method=method):
                for flags in (
                    {"proof": False},
                    {"proof": "incorrect"},
                    {"origin": "https://foreign.example"},
                ):
                    self.expect(self.staff(actor, method, path, body, match=tag, **flags), 403)
                bad = body | {"org_id": str(B), "actor_id": str(fixture_id(302))}
                self.expect(self.staff(actor, method, path, bad, match=tag), 422)
                with ThreadPoolExecutor(1) as pool:
                    with self.owner() as conn:
                        conn.execute(
                            text("SELECT pg_advisory_xact_lock(hashtextextended(:org,2048))"),
                            {"org": str(A)},
                        )
                        pid = conn.scalar(text("SELECT pg_backend_pid()"))
                        pending = pool.submit(self.staff, actor, method, path, body, match=tag)
                        end = time.monotonic() + 2.5
                        while True:
                            waiting = self.sql(
                                """SELECT EXISTS(SELECT 1 FROM pg_locks WHERE NOT granted
                                AND locktype='advisory' AND :pid=ANY(pg_blocking_pids(pid)))""",
                                pid=pid,
                            )[0][0]
                            if waiting or time.monotonic() >= end or pending.done():
                                break
                            time.sleep(0.03)
                        self.assertTrue(
                            waiting, "HTTP mutation did not reach the contested authority fence"
                        )
                        conn.execute(
                            text(f"""UPDATE {OWNER}.organization_memberships
                            SET permission_revision=permission_revision+1
                            WHERE org_id=:org AND id=:actor"""),
                            {"org": A, "actor": fixture_id(301)},
                        )
                    self.expect(pending.result(timeout=7), 403)
        self.assertEqual(self.counts(fixture_id(3000)), baseline)
        self.assertEqual(
            self.sql(f"SELECT count(*) FROM {SUPPORT}.tickets WHERE org_id=:org", org=A), total
        )

    def test_pagination_traversal_cursor_binding_and_current_authority(self):
        a = self.login()
        b = self.login("admin-b")
        # Two same-transaction rows receive exactly the same timestamp.
        tied = sorted((uuid4(), uuid4()), reverse=True)
        with self.owner() as conn:
            for id_ in tied:
                conn.execute(
                    text(
                        f"INSERT INTO {SUPPORT}.tickets (org_id,id,subject) "
                        "VALUES (:org,:id,'Tie fixture')"
                    ),
                    {"org": A, "id": id_},
                )
                conn.execute(
                    text(f"""INSERT INTO {SUPPORT}.ticket_events
                    (org_id,id,ticket_id,event_type,ticket_revision,change)
                    VALUES (:org,:event,:ticket,'created',1,'{{}}')"""),
                    {"org": A, "event": uuid4(), "ticket": id_},
                )
        expected = [
            str(row.id)
            for row in self.sql(
                f"SELECT id FROM {SUPPORT}.tickets WHERE org_id=:org "
                "ORDER BY updated_at DESC,id DESC",
                org=A,
            )
        ]
        page = self.expect(self.staff(a, "GET", "/tickets"), 200)
        self.assertEqual(len(page["items"]), min(30, len(expected)))
        maximum = self.expect(self.staff(a, "GET", "/tickets?limit=100"), 200)
        self.assertEqual(len(maximum["items"]), len(expected))
        for ceiling in (0, 101):
            self.expect(self.staff(a, "GET", f"/tickets?limit={ceiling}"), 422)
        first = self.expect(self.staff(a, "GET", "/tickets?limit=1"), 200)
        cursor = first["next_cursor"]
        tail = "?" + urlencode({"cursor": cursor, "limit": 2})
        second = self.expect(self.staff(a, "GET", "/tickets" + tail), 200)
        self.assertEqual([first["items"][0]["id"], second["items"][0]["id"]], list(map(str, tied)))
        seen = []
        position = None
        while True:
            params = {"limit": 4} | ({"cursor": position} if position else {})
            page = self.expect(self.staff(a, "GET", "/tickets?" + urlencode(params)), 200)
            seen.extend(item["id"] for item in page["items"])
            position = page["next_cursor"]
            if not position:
                break
        self.assertEqual(seen, expected)
        for candidate in ("garbage", cursor[:-1] + ("0" if cursor[-1] != "0" else "1")):
            self.expect(self.staff(a, "GET", "/tickets?" + urlencode({"cursor": candidate})), 400)
        self.expect(self.staff(a, "GET", "/tickets" + tail + "&status=open"), 400)
        self.expect(self.staff(a, "GET", "/orders" + tail), 400)
        self.expect(self.staff(b, "GET", "/tickets" + tail, org="shop-b"), 400)
        self.sql(
            f"UPDATE {OWNER}.organization_memberships SET support_enabled=false "
            "WHERE org_id=:org AND id=:id",
            org=A,
            id=fixture_id(301),
        )
        try:
            self.expect(self.staff(a, "GET", "/tickets" + tail), 403)
        finally:
            self.sql(
                f"UPDATE {OWNER}.organization_memberships SET support_enabled=true "
                "WHERE org_id=:org AND id=:id",
                org=A,
                id=fixture_id(301),
            )

    def test_workspace_capabilities_and_assignment_eligibility(self):
        admin = self.login("shared")
        shop_a = self.expect(self.staff(admin, "GET", ""), 200)
        shop_b = self.expect(self.staff(admin, "GET", "", org="shop-b"), 200)
        self.assertIn("tickets:assign", shop_a["support_capabilities"])
        self.assertNotIn("tickets:assign", shop_b["support_capabilities"])
        self.assertIn("tickets:read", shop_b["support_capabilities"])
        self.expect(self.staff(admin, "GET", "/memberships", org="shop-b"), 403)
        members = self.expect(self.staff(admin, "GET", "/memberships"), 200)
        eligible = {entry["id"]: entry["assignment_eligible"] for entry in members["items"]}
        self.assertTrue(eligible[str(fixture_id(302))])
        self.assertFalse(eligible[str(fixture_id(304))])
        self.assertFalse(eligible[str(fixture_id(305))])
        change = (
            f"UPDATE {OWNER}.organization_memberships SET support_enabled=:enabled "
            "WHERE org_id=:org AND id=:id"
        )
        self.sql(change, enabled=False, org=A, id=fixture_id(303))
        try:
            limited = self.expect(self.staff(admin, "GET", ""), 200)
            self.assertEqual(limited["support_capabilities"], [])
            self.assertIn("members:read", limited["capabilities"])
            roster = self.expect(self.staff(admin, "GET", "/memberships"), 200)
            self.assertTrue(all(item["assignment_eligible"] is None for item in roster["items"]))
        finally:
            self.sql(change, enabled=True, org=A, id=fixture_id(303))

    def test_verified_synthetic_support_journey(self):
        key = uuid4()
        self.expect(self.public(key), 200)
        (first,) = self.by_key(key)
        self.assertEqual(
            (first.status, first.revision, first.messages, first.events), ("open", 1, 1, 1)
        )
        self.expect(self.public(key), 200)
        self.assertEqual(self.by_key(key), [first])
        staff = self.login()
        listed = self.expect(self.staff(staff, "GET", "/tickets?status=open&unassigned=true"), 200)
        self.assertIn(str(first.id), [item["id"] for item in listed["items"]])
        path = f"/tickets/{first.id}"
        detail = self.staff(staff, "GET", path)
        self.assertEqual(self.expect(detail, 200)["identity_state"], "unverified")
        (inbound,) = self.expect(self.staff(staff, "GET", path + "/messages"), 200)["items"]
        self.assertEqual(inbound["claim"]["verification"], "unverified")
        candidates = self.expect(
            self.staff(staff, "GET", "/orders?order_number=" + inbound["claim"]["order_number"]),
            200,
        )
        (order,) = candidates["items"]
        info = self.expect(self.staff(staff, "GET", "/orders/" + order["id"]), 200)
        self.assertEqual(
            (info["evidence"], info["fulfillments"][0]["status"]), ("internal_only", "delayed")
        )
        assignment = self.staff(
            staff,
            "POST",
            path + "/assignments",
            {"assignee_id": str(fixture_id(302))},
            match=detail[2]["ETag"],
        )
        self.expect(assignment, 200)
        self.expect(
            self.staff(staff, "POST", path + "/notes", {"body": "Internal candidate checked"}), 201
        )
        reply = self.expect(
            self.staff(staff, "POST", path + "/messages", {"body": "Synthetic local reply"}), 201
        )
        self.assertEqual(reply["delivery"], "not_attempted")
        final = self.staff(staff, "PATCH", path, {"status": "pending"}, match=assignment[2]["ETag"])
        self.expect(final, 200)
        history = self.expect(self.staff(staff, "GET", path + "/events"), 200)
        self.assertEqual(
            [item["event_type"] for item in history["items"]],
            ["created", "assignment_changed", "status_changed"],
        )
        self.assertEqual(
            len(self.expect(self.staff(staff, "GET", path + "/messages"), 200)["items"]), 2
        )
        other = self.login("admin-b")
        self.expect(self.staff(other, "GET", path), 404)
        self.expect(
            self.staff(
                other, "PATCH", path, {"status": "closed"}, org="shop-b", match=final[2]["ETag"]
            ),
            404,
        )
        self.assertEqual(self.counts(first.id), ("pending", "normal", fixture_id(302), 3, 2, 1, 3))
        print(
            json.dumps(
                {
                    "ticket_id": str(first.id),
                    "organization": "shop-a",
                    "initial": "open/1",
                    "final": "pending/3",
                    "assignee": str(fixture_id(302)),
                    "messages": 2,
                    "notes": 1,
                    "events": 3,
                    "local_reply": "not_attempted",
                    "replay": 200,
                    "foreign_read_and_write": 404,
                    "database_verified": True,
                }
            ),
            flush=True,
        )


if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(SupportAPI)
    result = unittest.TextTestRunner(stream=sys.stdout, verbosity=2).run(suite)
    raise SystemExit(0 if result.wasSuccessful() else 1)
