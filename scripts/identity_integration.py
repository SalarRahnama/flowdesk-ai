"""CP02-A experiments run inside the owned Compose project with real services."""

import asyncio
import hashlib
import json
import os
import secrets
import sys
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from http.cookies import SimpleCookie
from threading import Barrier
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import psycopg
from argon2 import PasswordHasher
from redis import Redis
from sqlalchemy import text

from flowdesk.migrate import REVISION, owner_engine
from flowdesk.settings import Settings
from flowdesk.staff_db import bind_org, runtime_pool
from flowdesk.staff_operator import fixture_id
from flowdesk.staff_security import PASSWORDS

CORE = Settings.from_env()
ORIGIN = sys.argv.pop()
PASSWORD = sys.stdin.readline().rstrip("\r\n")
A, B = fixture_id(101), fixture_id(102)
ROOT = "/api/v1"


class BrowserRequest:
    """Capture cookie propagation and keep credential values out of output."""

    def __init__(self):
        self.raw = {}
        self.csrf = ""

    def call(self, method, path, body=None, *, csrf=None, origin=ORIGIN, cookie=True):
        headers = {"Origin": origin}
        if cookie:
            headers["Cookie"] = "; ".join(f"{key}={value}" for key, value in self.raw.items())
        if csrf is not None:
            headers["X-CSRF-Token"] = csrf
        if body is not None:
            headers["Content-Type"] = "application/json"
            body = body if isinstance(body, bytes) else json.dumps(body).encode()
        request = Request("http://web:3000" + path, method=method, data=body, headers=headers)
        try:
            response = urlopen(request, timeout=7)
        except HTTPError as exc:
            response = exc
        with response:
            data = response.read()
            cookies = response.headers.get_all("Set-Cookie", [])
            for line in cookies:
                parsed = SimpleCookie()
                parsed.load(line)
                for key, value in parsed.items():
                    self.raw[key] = value.value
            return response.status, json.loads(data) if data else None, response.headers

    def login(self, name, password=PASSWORD):
        status, payload, _ = self.call("GET", ROOT + "/auth/csrf")
        if status != 200:
            raise AssertionError(f"pre-login returned HTTP {status}")
        result = self.call(
            "POST",
            ROOT + "/auth/login",
            {"email": name + "@flowdesk.test", "password": password},
            csrf=payload["csrf_token"],
        )
        if result[0] == 200:
            self.csrf = result[1]["csrf_token"]
        return result

    def edit(self, org, member, role, status="active", revision=1, grants=None):
        return self.call(
            "PATCH",
            f"{ROOT}/orgs/{org}/memberships/{member}",
            {
                "role": role,
                "status": status,
                "permission_revision": revision,
                "grants": grants or [],
            },
            csrf=self.csrf,
        )


def as_owner(conn):
    conn.execute(text("SET LOCAL ROLE flowdesk_schema_owner"))


class IdentityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if os.environ.get("FLOWDESK_AUTH_MODE") != "test" or "-cp01-" not in CORE.queue_namespace:
            raise RuntimeError("identity integration requires an isolated smoke project")
        cls.engine = owner_engine()
        cls.redis = Redis.from_url(str(CORE.redis_url), socket_timeout=1)

    @classmethod
    def tearDownClass(cls):
        cls.redis.close()
        cls.engine.dispose()

    def setUp(self):
        keys = list(self.redis.scan_iter(f"{CORE.queue_namespace}:login:*"))
        if keys:
            self.redis.delete(*keys)

    def signed_in(self, name):
        client = BrowserRequest()
        status, payload, headers = client.login(name)
        self.assertEqual(status, 200, f"login category={payload.get('error', {}).get('code')}")
        return client, payload, headers

    def test_schema_fixture_and_function_catalog(self):
        with self.engine.begin() as conn:
            as_owner(conn)
            actual = conn.execute(
                text("SELECT tablename FROM pg_tables WHERE schemaname='flowdesk_identity_data'")
            ).scalars()
            self.assertEqual(
                set(actual), {"organizations", "users", "organization_memberships", "sessions"}
            )
            overlap = conn.scalar(
                text(
                    "SELECT count(*) FROM flowdesk_identity_data.organization_memberships "
                    "WHERE id=:mid"
                ),
                {"mid": fixture_id(301)},
            )
            self.assertEqual(overlap, 2)
            indexes = conn.execute(
                text("SELECT indexname FROM pg_indexes WHERE schemaname='flowdesk_identity_data'")
            ).scalars()
            self.assertTrue(
                {"memberships_by_user", "sessions_by_user_expiry"}.issubset(set(indexes))
            )
            roles = conn.execute(
                text(
                    "SELECT rolcanlogin, rolsuper, rolbypassrls FROM pg_roles "
                    "WHERE rolname IN ('flowdesk_identity', 'flowdesk_membership_admin')"
                )
            ).all()
            self.assertEqual(roles, [(False, False, False)] * 2)
            definers = conn.execute(
                text(
                    "SELECT p.proconfig, pg_get_userbyid(p.proowner) FROM pg_proc p "
                    "JOIN pg_namespace n ON n.oid=p.pronamespace "
                    "WHERE n.nspname='flowdesk_api' AND p.prosecdef"
                )
            ).all()
            self.assertEqual(len(definers), 8)
            self.assertTrue(
                all(
                    config == ["search_path=pg_catalog, pg_temp"]
                    and owner
                    in {
                        "flowdesk_identity",
                        "flowdesk_membership_admin",
                    }
                    for config, owner in definers
                )
            )

    def test_authentication_generic_failures_invalid_and_oversized_input(self):
        client, actor, _ = self.signed_in("agent-a")
        self.assertEqual(actor["email"], "agent-a@flowdesk.test")
        failures = [
            BrowserRequest().login("agent-a", "incorrect"),
            BrowserRequest().login("nonexistent"),
            BrowserRequest().login("disabled"),
        ]
        self.assertEqual([status for status, _, _ in failures], [401] * 3)
        self.assertEqual(len({result[1]["error"]["message"] for result in failures}), 1)
        self.assertEqual(client.call("POST", ROOT + "/auth/login", b"{")[0], 422)
        self.assertEqual(client.call("POST", ROOT + "/auth/login", b"x" * 4097)[0], 413)
        self.assertNotIn("password", client.call("POST", ROOT + "/auth/login", b"{}")[1])

    def test_password_rehash_and_password_storage(self):
        legacy = PasswordHasher(time_cost=2, memory_cost=19456, parallelism=1).hash(PASSWORD)
        with self.engine.begin() as conn:
            as_owner(conn)
            conn.execute(
                text("UPDATE flowdesk_identity_data.users SET password_hash=:legacy WHERE id=:uid"),
                {"legacy": legacy, "uid": fixture_id(202)},
            )
        self.signed_in("agent-a")
        with self.engine.begin() as conn:
            as_owner(conn)
            value = conn.scalar(
                text("SELECT password_hash FROM flowdesk_identity_data.users WHERE id=:uid"),
                {"uid": fixture_id(202)},
            )
        self.assertTrue(PASSWORDS.verify(value, PASSWORD))
        self.assertFalse(PASSWORDS.check_needs_rehash(value))
        self.assertTrue(value != legacy and value != PASSWORD)

    def test_sessions_rotation_logout_replay_and_digest_only(self):
        client, _, headers = self.signed_in("agent-a")
        raw = client.raw["flowdesk_dev"]
        self.assertEqual(len(raw), 43)
        session_header = next(
            line for line in headers.get_all("Set-Cookie") if line.startswith("flowdesk_dev=")
        )
        cookie = SimpleCookie()
        cookie.load(session_header)
        attrs = cookie["flowdesk_dev"]
        self.assertTrue(bool(attrs["httponly"]) and not attrs["secure"])
        self.assertEqual((attrs["path"], attrs["samesite"], attrs["domain"]), ("/", "lax", ""))
        self.assertEqual(client.call("GET", ROOT + "/auth/session")[0], 200)
        replay = BrowserRequest()
        replay.raw["flowdesk_dev"] = raw
        self.assertEqual(client.login("agent-a")[0], 200)
        self.assertTrue(client.raw["flowdesk_dev"] != raw)
        self.assertEqual(replay.call("GET", ROOT + "/auth/session")[0], 401)
        digest = hashlib.sha256(client.raw["flowdesk_dev"].encode()).digest()
        with self.engine.begin() as conn:
            as_owner(conn)
            db = conn.execute(
                text(
                    "SELECT token_digest, octet_length(token_digest) "
                    "FROM flowdesk_identity_data.sessions "
                    "WHERE token_digest=:value"
                ),
                {"value": digest},
            ).one()
            self.assertTrue(bytes(db[0]) == digest and db[1] == 32)
        replay.raw["flowdesk_dev"] = client.raw["flowdesk_dev"]
        self.assertEqual(client.call("POST", ROOT + "/auth/logout", csrf=client.csrf)[0], 204)
        self.assertEqual(replay.call("GET", ROOT + "/auth/session")[0], 401)
        for value in ("bad-cookie", secrets.token_urlsafe(32)):
            replay.raw["flowdesk_dev"] = value
            self.assertEqual(replay.call("GET", ROOT + "/auth/session")[0], 401)

    def test_sessions_idle_absolute_and_disabled_account(self):
        for kind in ("idle", "absolute", "disabled"):
            client, _, _ = self.signed_in("agent-a")
            digest = hashlib.sha256(client.raw["flowdesk_dev"].encode()).digest()
            with self.engine.begin() as conn:
                as_owner(conn)
                if kind == "disabled":
                    conn.execute(
                        text(
                            "UPDATE flowdesk_identity_data.users SET status='disabled' "
                            "WHERE id=:uid"
                        ),
                        {"uid": fixture_id(202)},
                    )
                else:
                    absolute = "1" if kind == "absolute" else "0"
                    conn.execute(
                        text(
                            "UPDATE flowdesk_identity_data.sessions "
                            "SET issued_at=now()-interval '2 hours', "
                            "last_activity_at=now()-interval '2 hours', "
                            "idle_expires_at=now()-interval '1 minute', absolute_expires_at="
                            f"CASE WHEN {absolute}=1 THEN now()-interval '1 minute' "
                            "ELSE absolute_expires_at END "
                            "WHERE token_digest=:value"
                        ),
                        {"value": digest},
                    )
            try:
                self.assertEqual(client.call("GET", ROOT + "/auth/session")[0], 401, kind)
            finally:
                if kind == "disabled":
                    with self.engine.begin() as conn:
                        as_owner(conn)
                        conn.execute(
                            text(
                                "UPDATE flowdesk_identity_data.users SET status='active' "
                                "WHERE id=:uid"
                            ),
                            {"uid": fixture_id(202)},
                        )
                    self.assertEqual(client.call("GET", ROOT + "/auth/session")[0], 401)

    def test_explicit_activity_renews_idle_without_moving_absolute_expiry(self):
        client, _, _ = self.signed_in("agent-a")
        digest = hashlib.sha256(client.raw["flowdesk_dev"].encode()).digest()
        statement = text(
            "SELECT last_activity_at, idle_expires_at, absolute_expires_at "
            "FROM flowdesk_identity_data.sessions WHERE token_digest=:digest"
        )
        with self.engine.begin() as conn:
            as_owner(conn)
            conn.execute(
                text(
                    "UPDATE flowdesk_identity_data.sessions "
                    "SET issued_at=now()-interval '2 hours', "
                    "last_activity_at=now()-interval '1 minute', "
                    "idle_expires_at=now()+interval '1 minute' "
                    "WHERE token_digest=:digest"
                ),
                {"digest": digest},
            )
            before = conn.execute(statement, {"digest": digest}).one()
        self.assertEqual(client.call("POST", ROOT + "/auth/activity")[0], 403)
        self.assertEqual(client.call("POST", ROOT + "/auth/activity", csrf=client.csrf)[0], 204)
        with self.engine.begin() as conn:
            as_owner(conn)
            after = conn.execute(statement, {"digest": digest}).one()
        self.assertGreater(after.last_activity_at, before.last_activity_at)
        self.assertGreater(after.idle_expires_at, before.idle_expires_at)
        self.assertEqual(after.absolute_expires_at, before.absolute_expires_at)

    def test_csrf_required_for_login_logout_and_membership(self):
        client = BrowserRequest()
        _, proof, _ = client.call("GET", ROOT + "/auth/csrf")
        proof = proof["csrf_token"]
        payload = {"email": "admin-a@flowdesk.test", "password": PASSWORD}
        for header, origin in ((None, ORIGIN), ("wrong", ORIGIN), (proof, "https://foreign.test")):
            self.assertEqual(
                client.call("POST", ROOT + "/auth/login", payload, csrf=header, origin=origin)[0],
                403,
            )
        self.assertEqual(client.login("admin-a")[0], 200)
        for header, origin in (
            (None, ORIGIN),
            ("wrong", ORIGIN),
            (client.csrf, "https://foreign.test"),
        ):
            self.assertEqual(
                client.call("POST", ROOT + "/auth/logout", csrf=header, origin=origin)[0], 403
            )
        self.assertEqual(
            client.call(
                "PATCH",
                ROOT + "/orgs/shop-a/memberships/" + str(fixture_id(302)),
                {"role": "support", "status": "active", "permission_revision": 1},
            )[0],
            403,
        )
        self.assertEqual(client.call("POST", ROOT + "/auth/logout", csrf=client.csrf)[0], 204)

    def test_tenant_reads_grants_cross_tenant_and_suspended_org(self):
        a, _, _ = self.signed_in("agent-a")
        b, _, _ = self.signed_in("agent-b")
        shared, _, _ = self.signed_in("shared")
        revoked, _, _ = self.signed_in("revoked")
        self.assertEqual(a.call("GET", ROOT + "/orgs/shop-a")[0], 200)
        self.assertEqual(a.call("GET", ROOT + "/orgs/shop-b")[0], 404)
        self.assertEqual(b.call("GET", ROOT + "/orgs/shop-a")[0], 404)
        self.assertEqual(a.call("GET", ROOT + "/orgs/shop-a/memberships")[0], 403)
        self.assertEqual(revoked.call("GET", ROOT + "/orgs/shop-a")[0], 404)
        self.assertEqual(a.edit("shop-a", fixture_id(301), "support")[0], 403)
        self.assertEqual(shared.edit("shop-b", fixture_id(301), "support")[0], 403)
        orgs = shared.call("GET", ROOT + "/organizations")[1]["items"]
        self.assertEqual(
            [(org["slug"], org["role"]) for org in orgs],
            [
                ("shop-a", "administrator"),
                ("shop-b", "support"),
            ],
        )
        with self.engine.begin() as conn:
            as_owner(conn)
            conn.execute(
                text(
                    "UPDATE flowdesk_identity_data.organizations SET status='suspended' "
                    "WHERE slug='shop-b'"
                )
            )
        try:
            self.assertEqual(b.call("GET", ROOT + "/orgs/shop-b")[0], 404)
        finally:
            with self.engine.begin() as conn:
                as_owner(conn)
                conn.execute(
                    text(
                        "UPDATE flowdesk_identity_data.organizations SET status='active' "
                        "WHERE slug='shop-b'"
                    )
                )

    def test_membership_authorization_revision_and_revocation(self):
        admin, _, _ = self.signed_in("admin-a")
        agent, _, _ = self.signed_in("agent-a")
        member = fixture_id(302)
        endpoint = ROOT + "/orgs/shop-a/memberships/"
        initial = admin.call("GET", endpoint + str(member))[1]["permission_revision"]
        create = admin.call(
            "POST",
            ROOT + "/orgs/shop-a/memberships",
            {"user_id": str(fixture_id(204)), "role": "support"},
            csrf=admin.csrf,
        )
        self.assertEqual(create[0], 201)
        self.assertEqual(admin.call("GET", create[2]["Location"])[0], 200)
        self.assertEqual(admin.edit("shop-b", member, "administrator")[0], 404)
        self.assertEqual(admin.edit("shop-a", fixture_id(900), "support")[0], 404)
        self.assertEqual(admin.edit("shop-a", fixture_id(301), "support")[0], 403)
        self.assertEqual(
            admin.edit("shop-a", member, "administrator", grants=["members:read"])[0], 422
        )
        try:
            self.assertEqual(
                admin.edit("shop-a", member, "administrator", revision=initial)[0], 200
            )
            result = agent.call("GET", ROOT + "/orgs/shop-a")[1]
            self.assertIn("members:manage", result["capabilities"])
            self.assertEqual(result["permission_revision"], initial + 1)
            self.assertEqual(admin.edit("shop-a", member, "support", revision=initial)[0], 409)
            self.assertEqual(
                admin.edit("shop-a", member, "support", status="revoked", revision=initial + 1)[0],
                200,
            )
            self.assertEqual(agent.call("GET", ROOT + "/orgs/shop-a")[0], 404)
        finally:
            with self.engine.begin() as conn:
                as_owner(conn)
                conn.execute(
                    text(
                        "DELETE FROM flowdesk_identity_data.organization_memberships "
                        "WHERE org_id=:a AND id=:mid"
                    ),
                    {"a": A, "mid": create[1]["id"]},
                )
                conn.execute(
                    text(
                        "UPDATE flowdesk_identity_data.organization_memberships "
                        "SET role='support',status='active',permission_revision=1 "
                        "WHERE org_id=:a AND id=:mid"
                    ),
                    {"a": A, "mid": member},
                )

    def test_concurrent_last_admin_remains(self):
        one, _, _ = self.signed_in("admin-a")
        other, _, _ = self.signed_in("shared")
        gate = Barrier(2, timeout=5)

        def demote(client, member):
            gate.wait()
            return client.edit("shop-a", member, "support")

        with ThreadPoolExecutor(2) as pool:
            jobs = [
                pool.submit(demote, one, fixture_id(303)),
                pool.submit(demote, other, fixture_id(301)),
            ]
            self.assertEqual(sorted(job.result()[0] for job in jobs), [200, 403])
        with self.engine.begin() as conn:
            as_owner(conn)
            total = conn.scalar(
                text(
                    "SELECT count(*) FROM flowdesk_identity_data.organization_memberships "
                    "WHERE org_id=:a AND role='administrator' AND status='active'"
                ),
                {"a": A},
            )
            conn.execute(
                text(
                    "UPDATE flowdesk_identity_data.organization_memberships "
                    "SET role='administrator', permission_revision=1 "
                    "WHERE org_id=:a AND id IN (:id1,:id2)"
                ),
                {"a": A, "id1": fixture_id(301), "id2": fixture_id(303)},
            )
        self.assertEqual(total, 1)
        # B has exactly one administrator. Self-removal is rejected.
        admin_b, _, _ = self.signed_in("admin-b")
        self.assertEqual(admin_b.edit("shop-b", fixture_id(301), "support")[0], 403)
        from sqlalchemy.exc import IntegrityError

        with self.assertRaises(IntegrityError), self.engine.begin() as conn:
            as_owner(conn)
            conn.execute(
                text("UPDATE flowdesk_identity_data.users SET status='disabled' WHERE id=:uid"),
                {"uid": fixture_id(203)},
            )

    def test_login_throttle_concurrency_and_window(self):
        def hit(_):
            return BrowserRequest().login("rate-probe", "incorrect")

        with ThreadPoolExecutor(8) as pool:
            results = list(pool.map(hit, range(8)))
        self.assertEqual(sorted(item[0] for item in results), [401] * 5 + [429] * 3)
        self.assertTrue(all(int(h["Retry-After"]) > 0 for status, _, h in results if status == 429))
        deadline = time.monotonic() + 8
        while self.redis.keys(f"{CORE.queue_namespace}:login:*") and time.monotonic() < deadline:
            time.sleep(0.1)
        self.assertEqual(hit(0)[0], 401)

    def test_migration_mismatch_removes_readiness_but_not_liveness(self):
        client, _, _ = self.signed_in("agent-a")
        with self.engine.begin() as conn:
            as_owner(conn)
            conn.execute(
                text("UPDATE flowdesk_meta.alembic_version SET version_num='incompatible'")
            )
        try:
            self.assertEqual(client.call("GET", "/api/health/live")[0], 200)
            self.assertEqual(client.call("GET", "/api/health/ready")[0], 503)
            self.assertEqual(client.call("GET", ROOT + "/auth/session")[0], 503)
        finally:
            with self.engine.begin() as conn:
                as_owner(conn)
                conn.execute(
                    text("UPDATE flowdesk_meta.alembic_version SET version_num=:v"), {"v": REVISION}
                )
        self.assertEqual(client.call("GET", "/api/health/ready")[0], 200)

    def test_runtime_privileges_and_rls_write_scope(self):
        table = "flowdesk_identity_data.organization_memberships"
        conn = psycopg.connect(**CORE.db_options(), autocommit=True)
        with conn:
            flags = conn.execute(
                "SELECT rolsuper,rolbypassrls,rolcreaterole FROM pg_roles "
                "WHERE rolname=current_user"
            ).fetchone()
            self.assertEqual(flags, (False, False, False))
            for statement in (
                "SELECT password_hash FROM flowdesk_identity_data.users",
                "SELECT token_digest FROM flowdesk_identity_data.sessions",
                "SELECT slug FROM flowdesk_identity_data.organizations",
                "SET ROLE flowdesk_schema_owner",
                "SET ROLE flowdesk_identity",
                "SET ROLE flowdesk_migrator",
                "SET ROLE flowdesk_membership_admin",
                "SELECT flowdesk_api.protect_user_transition()",
                f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY",
                "CREATE TABLE flowdesk_identity_data.unauthorized (id int)",
                "CREATE FUNCTION flowdesk_api.unauthorized() "
                "RETURNS int LANGUAGE sql AS 'SELECT 1'",
                f"INSERT INTO {table}(org_id,id,user_id,role,status) VALUES "
                f"('{B}','{fixture_id(901)}','{fixture_id(202)}','support','active')",
                f"UPDATE {table} SET status='revoked' WHERE org_id='{B}'",
                f"DELETE FROM {table} WHERE org_id='{B}'",
            ):
                with self.assertRaises(
                    (psycopg.errors.InsufficientPrivilege, psycopg.errors.UndefinedTable)
                ):
                    conn.execute(statement)
        with self.engine.begin() as db:
            as_owner(db)
            policy = db.execute(
                text(
                    "SELECT relrowsecurity, relforcerowsecurity FROM pg_class "
                    "WHERE oid='flowdesk_identity_data.organization_memberships'::regclass"
                )
            ).one()
            self.assertEqual(tuple(policy), (True, True))
            db.execute(text("SET LOCAL ROLE flowdesk_membership_admin"))
            db.execute(text("SELECT set_config('flowdesk.org_id', :v, true)"), {"v": str(A)})
            count = db.execute(
                text(f"UPDATE {table} SET status='revoked' WHERE org_id=:b"), {"b": B}
            )
            self.assertEqual(count.rowcount, 0)
            with self.assertRaises(psycopg.errors.InsufficientPrivilege):
                raw = db.connection.driver_connection
                with raw.transaction():
                    raw.execute(
                        f"INSERT INTO {table}(org_id,id,user_id,role,status) "
                        "VALUES (%s,%s,%s,%s,%s)",
                        (B, fixture_id(901), fixture_id(202), "support", "active"),
                    )
        with self.engine.begin() as db:
            as_owner(db)
            self.assertEqual(
                db.scalar(
                    text(
                        f"SELECT count(*) FROM {table} "
                        "WHERE org_id=:b AND status='active' "
                        "AND id IN (:id1,:id2,:id3)"
                    ),
                    {
                        "b": B,
                        "id1": fixture_id(301),
                        "id2": fixture_id(302),
                        "id3": fixture_id(303),
                    },
                ),
                3,
            )

    def test_pool_same_connection_after_commit_rollback_error_and_cancellation(self):
        async def sample():
            table = "flowdesk_identity_data.organization_memberships"
            async with runtime_pool(CORE, max_size=1) as pool:

                async def check(org, expected, pid=None):
                    async with pool.connection() as conn, conn.transaction():
                        identity = (
                            await (await conn.execute("SELECT pg_backend_pid() AS pid")).fetchone()
                        )["pid"]
                        if pid is not None:
                            self.assertEqual(identity, pid)
                        if org is not None:
                            await conn.execute(
                                "SELECT set_config('flowdesk.org_id', %s, true)", (org,)
                            )
                        rows = await (
                            await conn.execute(f"SELECT DISTINCT org_id FROM {table}")
                        ).fetchall()
                        self.assertEqual({row["org_id"] for row in rows}, expected)
                        return identity

                pid = await check(str(A), {A})
                for value in (None, "", "malformed", str(fixture_id(900))):
                    await check(value, set(), pid)
                await check(str(B), {B}, pid)
                for error in (RuntimeError, psycopg.errors.DivisionByZero):
                    with self.assertRaises(error):
                        async with pool.connection() as conn, conn.transaction():
                            await bind_org(conn, A)
                            if error is RuntimeError:
                                raise RuntimeError("intentional rollback")
                            await conn.execute("SELECT 1/0")
                    await check(None, set(), pid)
                    await check(str(B), {B}, pid)

                async def sleeping():
                    async with pool.connection() as conn, conn.transaction():
                        await bind_org(conn, A)
                        await conn.execute("SELECT pg_sleep(30) /* cp02a-cancel-probe */")

                task = asyncio.create_task(sleeping())
                observer = await psycopg.AsyncConnection.connect(
                    **CORE.db_options(), autocommit=True
                )
                async with observer:
                    end = time.monotonic() + 2
                    while time.monotonic() < end:
                        active = await (
                            await observer.execute(
                                "SELECT state='active' AND query LIKE '%%cp02a-cancel-probe%%' "
                                "FROM pg_stat_activity WHERE pid=%s",
                                (pid,),
                            )
                        ).fetchone()
                        if active == (True,):
                            break
                        await asyncio.sleep(0.02)
                    else:
                        task.cancel()
                        await asyncio.gather(task, return_exceptions=True)
                        self.fail("long query did not start")
                    task.cancel()
                    with self.assertRaises(asyncio.CancelledError):
                        await task
                await check(None, set(), pid)
                await check(str(B), {B}, pid)
                killer = await psycopg.AsyncConnection.connect(**CORE.db_options(), autocommit=True)
                async with killer:
                    killed = await (
                        await killer.execute("SELECT pg_terminate_backend(%s)", (pid,))
                    ).fetchone()
                    self.assertEqual(killed, (True,))
                replacement = await check(None, set())
                self.assertNotEqual(replacement, pid)
                print(
                    f"POOL: backend {pid} reused after commit, rollback, error, and cancellation. "
                    f"Replaced failed backend with {replacement}."
                )

        asyncio.run(sample())


if __name__ == "__main__":
    unittest.main(testRunner=unittest.TextTestRunner(stream=sys.stdout, verbosity=2))
