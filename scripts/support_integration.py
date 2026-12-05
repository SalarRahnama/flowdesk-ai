"""CP02-B experiments on PostgreSQL inside the owned Compose test project."""

import asyncio
import hashlib
import json
import os
import secrets
import sys
import unittest
from contextlib import contextmanager
from uuid import uuid4

import psycopg
from psycopg import sql
from psycopg.types.json import Jsonb
from sqlalchemy import text

from flowdesk import support_db as repo
from flowdesk import support_schema as schema
from flowdesk.migrate import REVISION, owner_engine
from flowdesk.settings import DB_MIGRATOR, DB_OWNER, DB_RUNTIME, Settings
from flowdesk.staff_db import bind_org, runtime_pool
from flowdesk.staff_operator import fixture_id
from flowdesk.support_fixtures import FixtureConflict, build_fixture, seed_business

CORE = Settings.from_env()
A, B = fixture_id(101), fixture_id(102)
DATA = {A: build_fixture(101), B: build_fixture(102)}
TABLES = tuple(schema.metadata.sorted_tables)
ORG_LOCK = "SELECT pg_advisory_xact_lock(hashtextextended(%s,2048))"
ORG_STATUS = "UPDATE flowdesk_identity_data.organizations SET status=%s WHERE id=%s"
USER_STATUS = "UPDATE flowdesk_identity_data.users SET status=%s WHERE id=%s"
REVOKE = "UPDATE flowdesk_identity_data.sessions SET revoked_at=now() WHERE token_digest=%s"


def query(template, table):
    """Interpolate only a known schema/table identifier in test SQL."""
    return sql.SQL(template).format(sql.Identifier(schema.SCHEMA, table.name))


def add(conn, table, row):
    field_list = sql.SQL(", ").join(map(sql.Identifier, row))
    args = sql.SQL(", ").join(sql.Placeholder() for _ in row)
    conn.execute(
        sql.SQL("INSERT INTO {} ({}) VALUES ({})").format(
            sql.Identifier(schema.SCHEMA, table.name), field_list, args
        ),
        [Jsonb(value) if isinstance(value, dict) else value for value in row.values()],
    )


@contextmanager
def owner():
    params = CORE.db_options() | {
        "user": DB_MIGRATOR,
        "password": os.environ["FLOWDESK_MIGRATION_PASSWORD"],
    }
    with psycopg.connect(**params, autocommit=True) as conn:
        conn.execute(sql.SQL("SET ROLE {}").format(sql.Identifier(DB_OWNER)))
        yield conn


def runtime():
    return psycopg.connect(**CORE.db_options(), autocommit=True)


def bind(conn, value):
    conn.execute("SELECT set_config('flowdesk.org_id', %s, true)", (str(value),))


def mint_session(user_id=fixture_id(202)):
    """Create one short synthetic session with the same digest-only storage invariant."""
    digest = hashlib.sha256(secrets.token_bytes(32)).digest()
    with owner() as conn:
        conn.execute(
            """INSERT INTO flowdesk_identity_data.sessions
               (id,user_id,token_digest,issued_at,last_activity_at,idle_expires_at,absolute_expires_at)
               VALUES (%s,%s,%s,now(),now(),now()+interval '10 minutes',now()+interval '1 hour')""",
            (uuid4(), user_id, digest),
        )
    return digest


class SupportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if os.environ.get("FLOWDESK_AUTH_MODE") != "test" or "-cp01-" not in CORE.queue_namespace:
            raise RuntimeError("support integration requires an isolated smoke project")

    def assert_rejection(self, conn, statement, params=None, *, state, reason=None):
        with self.assertRaises(psycopg.Error) as failure, conn.transaction():
            conn.execute(statement, params)
        self.assertEqual(failure.exception.sqlstate, state)
        if reason is not None:
            self.assertIn(reason, failure.exception.diag.message_primary)

    def verify_unchanged(self, conn, table, expected, scope):
        result = conn.execute(
            query("SELECT to_jsonb(t) FROM {} AS t WHERE org_id=%s ORDER BY id", table), (scope,)
        ).fetchall()
        self.assertEqual(result, expected, table.name)

    def test_catalog_runtime_policy_and_default_privileges(self):
        with owner() as admin, runtime() as conn:
            login = conn.execute(
                """SELECT current_user, rolsuper, rolbypassrls, rolcreaterole
                   FROM pg_roles WHERE rolname=current_user"""
            ).fetchone()
            self.assertEqual(login, (DB_RUNTIME, False, False, False))
            version = admin.execute(
                "SELECT version_num FROM flowdesk_meta.alembic_version"
            ).fetchone()
            self.assertEqual(version, (REVISION,))
            catalog = admin.execute(
                """SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity,
                          pg_get_userbyid(c.relowner)
                   FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
                   WHERE n.nspname='flowdesk_support' AND c.relkind='r'"""
            ).fetchall()
            self.assertEqual(set(catalog), {(table.name, True, True, DB_OWNER) for table in TABLES})
            identity = admin.execute(
                """SELECT c.relname,c.relrowsecurity,c.relforcerowsecurity,
                          pg_get_userbyid(c.relowner)
                   FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
                   WHERE n.nspname='flowdesk_identity_data' AND c.relkind='r'"""
            ).fetchall()
            self.assertEqual(
                set(identity),
                {
                    (
                        name,
                        name == "organization_memberships",
                        name == "organization_memberships",
                        DB_OWNER,
                    )
                    for name in ("users", "sessions", "organizations", "organization_memberships")
                },
            )
            functions = admin.execute(
                """SELECT p.proname,pg_get_userbyid(p.proowner),p.prosecdef,p.proconfig,
                          has_function_privilege('flowdesk_runtime',p.oid,'EXECUTE'),
                          EXISTS (SELECT
                                  FROM aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a
                                  WHERE a.grantee=0)
                   FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
                   WHERE n.nspname IN ('flowdesk_support','flowdesk_api') AND
                     p.proname IN ('require_creation_event','enabled_intake_org',
                       'manage_membership','manage_membership_locked','touch_session')"""
            ).fetchall()
            public_execution = admin.execute(
                """SELECT p.proname FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
                   CROSS JOIN LATERAL aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a
                   WHERE n.nspname IN ('flowdesk_support','flowdesk_api') AND a.grantee=0"""
            ).fetchall()
            self.assertEqual(public_execution, [])
            defaults = admin.execute(
                """SELECT pg_get_userbyid(d.defaclrole)
                   FROM pg_default_acl d
                   WHERE d.defaclnamespace=0 AND d.defaclobjtype='f'
                     AND NOT EXISTS (SELECT FROM aclexplode(d.defaclacl) a WHERE a.grantee=0)"""
            ).fetchall()
            self.assertTrue(
                {
                    (DB_OWNER,),
                    ("flowdesk_identity",),
                    ("flowdesk_intake",),
                    ("flowdesk_membership_admin",),
                }.issubset(defaults)
            )
            intake_escalation = admin.execute(
                """SELECT p.proname FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
                   WHERE n.nspname='flowdesk_api' AND p.prosecdef AND
                         has_function_privilege('flowdesk_intake',p.oid,'EXECUTE')"""
            ).fetchall()
            self.assertEqual(intake_escalation, [])
            self.assertEqual(
                {
                    (
                        name,
                        owner_,
                        definer,
                        path == ["search_path=pg_catalog, pg_temp"],
                        runtime_,
                        public,
                    )
                    for name, owner_, definer, path, runtime_, public in functions
                },
                {
                    ("require_creation_event", DB_OWNER, True, True, False, False),
                    ("enabled_intake_org", "flowdesk_intake", True, True, True, False),
                    ("manage_membership", "flowdesk_membership_admin", True, True, True, False),
                    (
                        "manage_membership_locked",
                        "flowdesk_membership_admin",
                        False,
                        True,
                        False,
                        False,
                    ),
                    ("touch_session", "flowdesk_identity", True, True, True, False),
                },
            )
            policies = admin.execute(
                "SELECT tablename,qual,with_check FROM pg_policies "
                "WHERE schemaname='flowdesk_support' AND policyname='runtime_tenant'"
            ).fetchall()
            self.assertEqual(len(policies), 8)
            self.assertTrue(
                all("bound_org()" in using and using == check for _, using, check in policies)
            )
            unexpected = admin.execute(
                """SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
                   CROSS JOIN LATERAL aclexplode(coalesce(c.relacl,acldefault('r',c.relowner))) a
                   WHERE n.nspname='flowdesk_support' AND c.relkind='r' AND a.grantee=0"""
            ).fetchone()
            self.assertEqual(unexpected, (0,))
            self.assertEqual(
                conn.execute(
                    "SELECT has_schema_privilege(current_user,'flowdesk_support','CREATE')"
                ).fetchone(),
                (False,),
            )
            for statement in (
                "SET ROLE flowdesk_schema_owner",
                "SET ROLE flowdesk_migrator",
                "SET ROLE flowdesk_membership_admin",
                "SET ROLE flowdesk_identity",
                "SELECT token_digest FROM flowdesk_identity_data.sessions",
                "SELECT password_hash FROM flowdesk_identity_data.users",
                "SELECT request_digest FROM flowdesk_support.ticket_messages",
                "ALTER TABLE flowdesk_support.tickets ADD COLUMN rejected text",
                "ALTER TABLE flowdesk_support.orders DISABLE ROW LEVEL SECURITY",
                "DROP POLICY runtime_tenant ON flowdesk_support.tickets",
                "SELECT flowdesk_api.manage_membership_locked(NULL,NULL,NULL,NULL,NULL,NULL,NULL)",
                "TRUNCATE flowdesk_support.customers",
                "CREATE TABLE flowdesk_support.rejected(id int)",
            ):
                with self.subTest(statement=statement):
                    self.assert_rejection(conn, statement, state="42501")
            print(
                "CATALOG: 12 owned entities, 9 FORCE RLS tables, no PUBLIC table grants; "
                "runtime is restricted"
            )

    def test_creation_history_guard_rejects_naked_runtime_insert_at_commit(self):
        insert = "INSERT INTO flowdesk_support.tickets (org_id,id,subject) VALUES (%s,%s,%s)"
        with runtime() as conn:
            missing, valid = uuid4(), uuid4()
            with self.assertRaises(psycopg.errors.CheckViolation) as failure, conn.transaction():
                bind(conn, A)
                conn.execute(insert, (A, missing, "Missing creation event"))
            self.assertEqual(
                failure.exception.diag.constraint_name, "ticket_creation_event_required"
            )
            with conn.transaction():
                bind(conn, A)
                conn.execute(insert, (A, valid, "Valid creation event"))
                conn.execute(
                    """INSERT INTO flowdesk_support.ticket_events
                       (org_id,id,ticket_id,actor_id,event_type,ticket_revision,change)
                       VALUES (%s,%s,%s,%s,'created',1,'{}')""",
                    (A, uuid4(), valid, fixture_id(301)),
                )
        with owner() as admin:
            self.assertEqual(
                admin.execute(
                    """SELECT t.id,t.revision,e.event_type,e.ticket_revision
                       FROM flowdesk_support.tickets t JOIN flowdesk_support.ticket_events e
                         ON (e.org_id,e.ticket_id)=(t.org_id,t.id)
                       WHERE t.org_id=%s AND t.id=%s""",
                    (A, valid),
                ).fetchall(),
                [(valid, 1, "created", 1)],
            )
            self.assertFalse(
                admin.execute(
                    "SELECT id FROM flowdesk_support.tickets WHERE id=%s", (missing,)
                ).fetchall()
            )

    def test_activity_does_not_renew_a_session_expired_during_row_lock(self):
        async def sample():
            digest = mint_session()
            async with runtime_pool(CORE, max_size=1) as pool, pool.connection() as conn:
                pid = (await (await conn.execute("SELECT pg_backend_pid() AS pid")).fetchone())[
                    "pid"
                ]
                select = """SELECT last_activity_at,idle_expires_at
                            FROM flowdesk_identity_data.sessions WHERE token_digest=%s"""
                with owner() as admin, runtime() as observer:
                    admin.execute(
                        """UPDATE flowdesk_identity_data.sessions
                           SET last_activity_at=issued_at,
                               idle_expires_at=clock_timestamp()+interval '500 ms'
                           WHERE token_digest=%s""",
                        (digest,),
                    )
                    with admin.transaction():
                        before = admin.execute(select + " FOR UPDATE", (digest,)).fetchone()
                        pending = asyncio.create_task(
                            conn.execute("SELECT flowdesk_api.touch_session(%s,1)", (digest,))
                        )
                        try:
                            async with asyncio.timeout(0.85):
                                while observer.execute(
                                    "SELECT wait_event_type FROM pg_stat_activity WHERE pid=%s",
                                    (pid,),
                                ).fetchone() != ("Lock",):
                                    await asyncio.sleep(0.005)
                                while not observer.execute(
                                    "SELECT clock_timestamp() >= %s", (before[1],)
                                ).fetchone()[0]:
                                    await asyncio.sleep(0.005)
                        except BaseException:
                            pending.cancel()
                            await asyncio.gather(pending, return_exceptions=True)
                            raise
                    await pending
                    self.assertEqual(admin.execute(select, (digest,)).fetchone(), before)
                    result = await (
                        await conn.execute(
                            "SELECT user_id FROM flowdesk_api.resolve_staff(%s)", (digest,)
                        )
                    ).fetchone()
                    self.assertIsNone(result)

        asyncio.run(sample())

    def test_visibility_each_table_and_tenant_fixture_counts(self):
        inventory = {}
        with runtime() as conn:
            for tenant in (A, B):
                other = B if tenant == A else A
                counts = {}
                with conn.transaction():
                    bind(conn, tenant)
                    for table in TABLES:
                        rows = conn.execute(query("SELECT org_id,id FROM {}", table)).fetchall()
                        self.assertEqual({org for org, _ in rows}, {tenant})
                        fixture_ids = {row["id"] for row in DATA[tenant][table]}
                        self.assertTrue(fixture_ids.issubset({id_ for _, id_ in rows}))
                        foreign = conn.execute(
                            query("SELECT id FROM {} WHERE org_id=%s", table), (other,)
                        ).fetchall()
                        self.assertEqual(foreign, [], table.name)
                        counts[table.name] = len(fixture_ids)
                inventory["shop-a" if tenant == A else "shop-b"] = counts
            for context in (None, "", "invalid-uuid", fixture_id(999)):
                with conn.transaction():
                    if context is not None:
                        bind(conn, context)
                    for table in TABLES:
                        self.assertEqual(
                            conn.execute(query("SELECT id FROM {}", table)).fetchall(), []
                        )
        print("INVENTORY " + json.dumps(inventory, sort_keys=True))

    def test_write_matrix_and_cross_tenant_target_contents(self):
        with owner() as admin, runtime() as conn, conn.transaction():
            bind(conn, A)
            for table in TABLES:
                with self.subTest(table=table.name):
                    before = admin.execute(
                        query("SELECT to_jsonb(t) FROM {} AS t WHERE org_id=%s ORDER BY id", table),
                        (B,),
                    ).fetchall()
                    before_a = admin.execute(
                        query("SELECT to_jsonb(t) FROM {} AS t WHERE org_id=%s ORDER BY id", table),
                        (A,),
                    ).fetchall()
                    row = DATA[B][table][0].copy()
                    row["id"] = uuid4()
                    # Runtime cannot supply created_at even on its one permitted insert table.
                    if table is schema.events:
                        row.pop("created_at")
                    with (
                        self.assertRaises(psycopg.errors.InsufficientPrivilege) as insert_error,
                        conn.transaction(),
                    ):
                        add(conn, table, row)
                    if table is schema.events:
                        self.assertIn(
                            "row-level security", insert_error.exception.diag.message_primary
                        )
                    else:
                        self.assertNotIn(
                            "row-level security", insert_error.exception.diag.message_primary
                        )
                    self.verify_unchanged(admin, table, before, B)

                    if table is schema.tickets:
                        result = conn.execute(
                            query("UPDATE {} SET priority='low' WHERE org_id=%s", table), (B,)
                        )
                        self.assertEqual(result.rowcount, 0)
                    else:
                        self.assert_rejection(
                            conn,
                            query("UPDATE {} SET id=id WHERE org_id=%s", table),
                            (B,),
                            state="42501",
                        )
                    self.verify_unchanged(admin, table, before, B)
                    self.assert_rejection(
                        conn, query("DELETE FROM {} WHERE org_id=%s", table), (B,), state="42501"
                    )
                    self.verify_unchanged(admin, table, before, B)
                    self.assert_rejection(
                        conn,
                        query("UPDATE {} SET org_id=%s WHERE org_id=%s", table),
                        (B, A),
                        state="42501",
                    )
                    self.verify_unchanged(admin, table, before, B)
                    self.verify_unchanged(admin, table, before_a, A)
            print(
                "WRITE MATRIX: cross-tenant event insert rejected by RLS; "
                "foreign ticket update count=0"
            )

    def test_all_composite_foreign_keys_independent_of_rls(self):
        member_only_a = fixture_id(305)
        customer_only_b, ticket_only_b, order_only_b = map(fixture_id, (1900, 3900, 2900))
        cases = (
            (schema.tickets, "customer_id", customer_only_b, A, 0),
            (schema.tickets, "assignee_id", member_only_a, B, 0),
            (schema.messages, "ticket_id", ticket_only_b, A, 0),
            (schema.messages, "author_id", member_only_a, B, 1),
            (schema.notes, "ticket_id", ticket_only_b, A, 0),
            (schema.notes, "author_id", member_only_a, B, 0),
            (schema.events, "ticket_id", ticket_only_b, A, 0),
            (schema.events, "actor_id", member_only_a, B, 0),
            (schema.orders, "customer_id", customer_only_b, A, 0),
            (schema.items, "order_id", order_only_b, A, 0),
            (schema.fulfillments, "order_id", order_only_b, A, 0),
        )
        with owner() as conn:
            for table, column, foreign, own, source in cases:
                with self.subTest(relationship=f"{table.name}.{column}"):
                    row = DATA[own][table][source] | {"id": uuid4(), column: foreign}
                    if table is schema.orders:
                        row["order_number"] = "SIM-NEGATIVE-1"
                    if table is schema.events and column == "actor_id":
                        row.update(
                            ticket_revision=50,
                            event_type="status_changed",
                            change={"from": "open", "to": "pending"},
                        )
                    with (
                        self.assertRaises(psycopg.errors.ForeignKeyViolation) as failure,
                        conn.transaction(),
                    ):
                        add(conn, table, row)
                    self.assertEqual(failure.exception.sqlstate, "23503")
                    exists = conn.execute(
                        query("SELECT id FROM {} WHERE org_id=%s AND id=%s", table),
                        (own, row["id"]),
                    ).fetchone()
                    self.assertIsNone(exists)
            print("REFERENCES: 11 own-tenant child rows rejected with 23503 using the owner policy")

    def test_constraints_duplicate_keys_money_and_message_provenance(self):
        cases = (
            (schema.customers, {"contact_status": "verified"}, "23514"),
            (schema.tickets, {"status": "invalid"}, "23514"),
            (schema.tickets, {"priority": "invalid"}, "23514"),
            (schema.tickets, {"revision": 0}, "23514"),
            (schema.messages, {"author_id": fixture_id(301)}, "23514"),
            (schema.messages, {"ingest_key": "missing-digest"}, "23514"),
            (schema.orders, {}, "23505"),
            (schema.orders, {"order_number": "SIM-NO-REF", "customer_id": None}, "23502"),
            (schema.orders, {"order_number": "SIM-BAD-CURRENCY", "currency": "XXX"}, "23514"),
            (schema.orders, {"order_number": "SIM-BAD-EXP", "currency_exponent": 3}, "23514"),
            (schema.orders, {"order_number": "SIM-BAD-TOTAL", "total_minor": -1}, "23514"),
            (schema.items, {}, "23505"),
            (schema.items, {"line_number": 70, "quantity": 0}, "23514"),
            (schema.items, {"line_number": 70, "unit_minor": -1}, "23514"),
            (schema.fulfillments, {"status": "invalid"}, "23514"),
        )
        with owner() as conn:
            for table, values, state in cases:
                with self.subTest(table=table.name, values=values):
                    row = DATA[A][table][0] | {"id": uuid4()} | values
                    with self.assertRaises(psycopg.Error) as fail, conn.transaction():
                        add(conn, table, row)
                    self.assertEqual(fail.exception.sqlstate, state)
                    self.assertIsNone(
                        conn.execute(
                            query("SELECT id FROM {} WHERE org_id=%s AND id=%s", table),
                            (A, row["id"]),
                        ).fetchone()
                    )
            # Prove uniqueness of the future idempotency pair and roll back the test data.
            original = DATA[A][schema.messages][0]
            ingest = original | {
                "id": uuid4(),
                "source": "intake",
                "ingest_key": "synthetic-key",
                "request_digest": b"\x01" * 32,
            }
            with self.assertRaises(psycopg.errors.UniqueViolation), conn.transaction():
                add(conn, schema.messages, ingest)
                add(conn, schema.messages, ingest | {"id": uuid4()})
            actual = conn.execute(
                "SELECT count(*) FROM flowdesk_support.ticket_messages "
                "WHERE ingest_key='synthetic-key'"
            ).fetchone()
            self.assertEqual(actual, (0,))

    def test_fixtures_preserve_operator_changes_and_relationships(self):
        with owner_engine().connect() as conn, conn.begin() as transaction:
            conn.execute(text("SET LOCAL ROLE flowdesk_schema_owner"))
            original = conn.scalar(
                text(
                    "SELECT display_name FROM flowdesk_support.customers WHERE org_id=:a AND id=:id"
                ),
                {"a": A, "id": fixture_id(1000)},
            )
            conn.execute(
                text(
                    "UPDATE flowdesk_support.customers SET display_name='local operator edit' "
                    "WHERE org_id=:a AND id=:id"
                ),
                {"a": A, "id": fixture_id(1000)},
            )
            with self.assertRaises(FixtureConflict), conn.begin_nested():
                seed_business(conn)
            self.assertEqual(
                conn.scalar(
                    text(
                        "SELECT display_name FROM flowdesk_support.customers "
                        "WHERE org_id=:a AND id=:id"
                    ),
                    {"a": A, "id": fixture_id(1000)},
                ),
                "local operator edit",
            )
            transaction.rollback()
        with owner() as conn:
            customer = conn.execute(
                "SELECT display_name FROM flowdesk_support.customers WHERE org_id=%s AND id=%s",
                (A, fixture_id(1000)),
            ).fetchone()
            self.assertEqual(customer, (original,))
            related = conn.execute(
                """SELECT count(*) FROM flowdesk_support.tickets t
                   WHERE t.revision <> (SELECT max(e.ticket_revision)
                       FROM flowdesk_support.ticket_events e
                       WHERE e.org_id=t.org_id AND e.ticket_id=t.id)"""
            ).fetchone()
            self.assertEqual(related, (0,))
            choices = conn.execute(
                "SELECT org_id,currency FROM flowdesk_support.orders "
                "WHERE order_number='SIM-1000' ORDER BY org_id"
            ).fetchall()
            self.assertEqual(choices, [(A, "USD"), (B, "EUR")])

    def test_typed_access_and_explain_under_runtime(self):
        async def sample():
            digest = mint_session()
            async with runtime_pool(CORE, max_size=1) as pool:
                async with repo.support_transaction(pool, digest, "shop-a") as scope:
                    matches = await repo.find_customers(scope, "ambiguous@shop-a.example", 10)
                    self.assertEqual(len(matches), 2)
                    self.assertTrue(all(c.contact_status == "unverified" for c in matches))
                    self.assertNotIn("contact_email", matches[0].model_dump())
                    self.assertEqual(
                        (await repo.get_customer(scope, fixture_id(1000))).id, fixture_id(1000)
                    )
                    self.assertIsNone(await repo.get_customer(scope, fixture_id(1900)))
                    ticket = await repo.get_ticket(scope, fixture_id(3001))
                    self.assertTrue(ticket.subject.endswith("[A]"))
                    self.assertEqual(ticket.status, "pending")
                    self.assertIsNone(await repo.get_ticket(scope, fixture_id(3900)))
                    self.assertIsNone((await repo.get_ticket(scope, fixture_id(3019))).customer_id)
                    self.assertEqual(len(await repo.ticket_messages(scope, ticket.id, 2)), 2)
                    self.assertTrue(
                        (await repo.internal_notes(scope, ticket.id))[0].body.startswith("Internal")
                    )
                    self.assertEqual(
                        (await repo.ticket_events(scope, ticket.id))[-1].ticket_revision,
                        ticket.revision,
                    )
                    with self.assertRaises(ValueError):
                        await repo.ticket_messages(scope, ticket.id, 101)
                    order = await repo.find_order(scope, "SIM-1004")
                    self.assertEqual(len(await repo.fulfillments(scope, order.id)), 2)
                    self.assertEqual(len(await repo.fulfillments(scope, fixture_id(2900))), 0)
                    self.assertEqual(
                        len(
                            await repo.order_items(
                                scope, (await repo.find_order(scope, "SIM-1003")).id
                            )
                        ),
                        3,
                    )
                    self.assertIsNone(await repo.find_order(scope, "SIM-9999"))

                    plans = {}
                    for name, statement, params in (
                        (
                            "ticket_recent",
                            "SELECT id, subject FROM flowdesk_support.tickets "
                            "WHERE org_id=%s ORDER BY updated_at DESC,id DESC LIMIT 10",
                            (A,),
                        ),
                        (
                            "ticket_status",
                            "SELECT id FROM flowdesk_support.tickets WHERE org_id=%s "
                            "AND status='open' ORDER BY updated_at DESC,id DESC LIMIT 10",
                            (A,),
                        ),
                        (
                            "ticket_priority",
                            """SELECT id FROM flowdesk_support.tickets WHERE org_id=%s
                                               AND priority='normal'
                                               ORDER BY updated_at DESC,id DESC LIMIT 10""",
                            (A,),
                        ),
                        (
                            "ticket_assignee",
                            """SELECT id FROM flowdesk_support.tickets WHERE org_id=%s
                                               AND assignee_id=%s AND status='open'
                                               ORDER BY updated_at DESC,id DESC LIMIT 10""",
                            (A, fixture_id(302)),
                        ),
                        (
                            "customer_contact",
                            """SELECT id FROM flowdesk_support.customers WHERE org_id=%s
                                                AND contact_email=%s ORDER BY id LIMIT 10""",
                            (A, "ambiguous@shop-a.example"),
                        ),
                        (
                            "order_number",
                            "SELECT id FROM flowdesk_support.orders "
                            "WHERE org_id=%s AND order_number=%s",
                            (A, "SIM-1004"),
                        ),
                        (
                            "messages",
                            """SELECT id FROM flowdesk_support.ticket_messages WHERE org_id=%s
                                         AND ticket_id=%s ORDER BY created_at,id LIMIT 10""",
                            (A, ticket.id),
                        ),
                        (
                            "events",
                            """SELECT id FROM flowdesk_support.ticket_events WHERE org_id=%s
                                       AND ticket_id=%s ORDER BY ticket_revision LIMIT 10""",
                            (A, ticket.id),
                        ),
                        (
                            "items",
                            """SELECT id FROM flowdesk_support.order_items WHERE org_id=%s
                                      AND order_id=%s ORDER BY line_number LIMIT 10""",
                            (A, order.id),
                        ),
                        (
                            "fulfillments",
                            "SELECT id FROM flowdesk_support.fulfillments WHERE org_id=%s "
                            "AND order_id=%s ORDER BY observed_at DESC,id DESC LIMIT 10",
                            (A, order.id),
                        ),
                    ):
                        result = await (
                            await scope.conn.execute("EXPLAIN (FORMAT JSON) " + statement, params)
                        ).fetchone()
                        root = next(iter(result.values()))[0]["Plan"]
                        nodes = [root]
                        selected = []
                        while nodes:
                            node = nodes.pop()
                            selected.append(node.get("Index Name", node["Node Type"]))
                            nodes.extend(node.get("Plans", []))
                        plans[name] = selected
                    self.assertEqual(len(plans), 10)
                    print("PLANS " + json.dumps(plans, sort_keys=True))
                a_admin = mint_session(fixture_id(205))
                async with repo.support_transaction(pool, a_admin, "shop-b") as scope:
                    b_ticket = await repo.get_ticket(scope, fixture_id(3001))
                    self.assertTrue(b_ticket.subject.endswith("[B]"))
                    self.assertEqual((await repo.find_order(scope, "SIM-1004")).currency, "EUR")

        asyncio.run(sample())

    def test_atomic_ticket_event_rollback_and_pool_reuse(self):
        async def sample():
            digest = mint_session()
            record_id = fixture_id(3018)
            async with runtime_pool(CORE, max_size=1) as pool:
                async with repo.support_transaction(pool, digest, "shop-a") as scope:
                    pid = (
                        await (
                            await scope.conn.execute("SELECT pg_backend_pid() AS pid")
                        ).fetchone()
                    )["pid"]
                    original = await repo.get_ticket(scope, record_id)
                    moved = await repo.transition_ticket(
                        scope, record_id, original.revision, repo.StatusChange(status="pending")
                    )
                    self.assertEqual(moved.revision, original.revision + 1)
                    self.assertEqual(
                        (await repo.ticket_events(scope, record_id))[-1].change,
                        {"from": "open", "to": "pending"},
                    )
                async with repo.support_transaction(pool, digest, "shop-a") as scope:
                    self.assertEqual(await repo.get_ticket(scope, record_id), moved)
                    event_count = len(await repo.ticket_events(scope, record_id))
                    self.assertEqual(
                        await repo.transition_ticket(
                            scope, record_id, moved.revision, repo.StatusChange(status="pending")
                        ),
                        moved,
                    )
                    self.assertEqual(len(await repo.ticket_events(scope, record_id)), event_count)
                with self.assertRaises(repo.RevisionConflict):
                    async with repo.support_transaction(pool, digest, "shop-a") as scope:
                        await repo.transition_ticket(
                            scope, record_id, original.revision, repo.StatusChange(status="closed")
                        )
                with self.assertRaisesRegex(RuntimeError, "test rollback"):
                    async with repo.support_transaction(pool, digest, "shop-a") as scope:
                        revised = await repo.transition_ticket(
                            scope,
                            record_id,
                            moved.revision,
                            repo.AssignmentChange(assignee_id=fixture_id(302)),
                        )
                        self.assertEqual(revised.revision, moved.revision + 1)
                        self.assertEqual(
                            (await repo.ticket_events(scope, record_id))[-1].event_type,
                            "assignment_changed",
                        )
                        raise RuntimeError("test rollback")
                with self.assertRaises(psycopg.errors.CheckViolation) as no_event:
                    async with repo.support_transaction(pool, digest, "shop-a") as scope:
                        await scope.conn.execute(
                            "UPDATE flowdesk_support.tickets "
                            "SET status='closed',revision=revision+1 "
                            "WHERE org_id=%s AND id=%s",
                            (A, record_id),
                        )
                self.assertEqual(no_event.exception.diag.constraint_name, "ticket_event_required")
                for revision, expected in (
                    (moved.revision, "23505"),
                    (moved.revision + 1, "23514"),
                ):
                    with self.assertRaises(psycopg.Error) as invalid_event:
                        async with repo.support_transaction(pool, digest, "shop-a") as scope:
                            await scope.conn.execute(
                                """INSERT INTO flowdesk_support.ticket_events
                                   (org_id,id,ticket_id,actor_id,event_type,ticket_revision,change)
                                   VALUES (%s,%s,%s,%s,'status_changed',%s,%s)""",
                                (
                                    A,
                                    uuid4(),
                                    record_id,
                                    scope.member_id,
                                    revision,
                                    Jsonb({"from": "open", "to": "pending"}),
                                ),
                            )
                    self.assertEqual(invalid_event.exception.sqlstate, expected)
                async with repo.support_transaction(pool, digest, "shop-a") as scope:
                    self.assertEqual(await repo.get_ticket(scope, record_id), moved)
                    self.assertEqual(len(await repo.ticket_events(scope, record_id)), event_count)
                    reprioritized = await repo.transition_ticket(
                        scope, record_id, moved.revision, repo.PriorityChange(priority="high")
                    )
                    self.assertEqual(reprioritized.revision, moved.revision + 1)
                    self.assertEqual(
                        (await repo.ticket_events(scope, record_id))[-1].event_type,
                        "priority_changed",
                    )
                async with pool.connection() as conn, conn.transaction():
                    same = (
                        await (await conn.execute("SELECT pg_backend_pid() AS pid")).fetchone()
                    )["pid"]
                    self.assertEqual(same, pid)
                    rows = await (
                        await conn.execute("SELECT id FROM flowdesk_support.tickets")
                    ).fetchall()
                    self.assertEqual(rows, [])
                    await bind_org(conn, B)
                    foreign = await (
                        await conn.execute("SELECT DISTINCT org_id FROM flowdesk_support.tickets")
                    ).fetchall()
                    self.assertEqual(foreign, [{"org_id": B}])
                print(
                    "ATOMICITY: paired commit passed and failed writes left history intact; "
                    f"backend {pid} reused"
                )

        asyncio.run(sample())

    def test_concurrent_ticket_writers_accept_one_revision(self):
        async def sample():
            one = mint_session(fixture_id(202))
            two = mint_session(fixture_id(201))
            ticket_id = fixture_id(3016)
            async with runtime_pool(CORE, max_size=2) as pool:
                gate = asyncio.Barrier(2)

                async def writer(digest, status):
                    try:
                        async with repo.support_transaction(pool, digest, "shop-a") as scope:
                            current = await repo.get_ticket(scope, ticket_id)
                            await gate.wait()
                            changed = await repo.transition_ticket(
                                scope, ticket_id, current.revision, repo.StatusChange(status=status)
                            )
                            return changed.status
                    except repo.RevisionConflict:
                        return "conflict"

                results = await asyncio.wait_for(
                    asyncio.gather(writer(one, "closed"), writer(two, "pending")), 8
                )
                self.assertEqual(results.count("conflict"), 1)
                self.assertEqual(len(set(results)), 2)
                async with repo.support_transaction(pool, one, "shop-a") as scope:
                    ticket = await repo.get_ticket(scope, ticket_id)
                    history = await repo.ticket_events(scope, ticket_id)
                    self.assertEqual(ticket.revision, 2)
                    self.assertEqual(len(history), 2)
                    self.assertEqual(history[-1].change["to"], ticket.status)
                print("CONCURRENT TICKETS: one writer committed and one stale writer conflicted")

        asyncio.run(sample())

    def test_authority_changes_after_scope_deny_mutation(self):
        async def sample():
            member = fixture_id(302)
            ticket_id = fixture_id(3017)
            member_stmt = """UPDATE flowdesk_identity_data.organization_memberships
                             SET status=%s,permission_revision=%s WHERE org_id=%s AND id=%s"""

            def change_authority(kind, digest, restore=False):
                with owner() as admin:
                    if kind in {"revision", "membership"}:
                        with admin.transaction():
                            admin.execute(ORG_LOCK, (str(A),))
                            status = "revoked" if kind == "membership" and not restore else "active"
                            admin.execute(member_stmt, (status, 1 if restore else 2, A, member))
                    elif kind == "organization":
                        admin.execute(ORG_STATUS, ("active" if restore else "suspended", A))
                    elif kind == "account":
                        admin.execute(
                            USER_STATUS, ("active" if restore else "disabled", fixture_id(202))
                        )
                    elif not restore:
                        admin.execute(REVOKE, (digest,))

            async with runtime_pool(CORE, max_size=1) as pool:
                for kind in ("revision", "membership", "organization", "account", "session"):
                    digest = mint_session()
                    try:
                        with self.assertRaises(repo.AuthorityChanged):
                            async with repo.support_transaction(pool, digest, "shop-a") as scope:
                                before = await repo.get_ticket(scope, ticket_id)
                                change_authority(kind, digest)
                                await repo.transition_ticket(
                                    scope,
                                    ticket_id,
                                    before.revision,
                                    repo.StatusChange(status="closed"),
                                )
                    finally:
                        change_authority(kind, digest, restore=True)
                    async with repo.support_transaction(pool, mint_session(), "shop-a") as scope:
                        self.assertEqual(await repo.get_ticket(scope, ticket_id), before)
                        self.assertEqual(
                            (await repo.ticket_events(scope, ticket_id))[-1].ticket_revision,
                            before.revision,
                        )
                print(
                    "AUTHORITY: late revision, membership revoke, suspension, disable "
                    "and session revoke blocked effects"
                )

        asyncio.run(sample())

    def test_session_lock_wait_rechecks_after_concurrent_revocation(self):
        async def sample():
            digest = mint_session()
            id_ = fixture_id(3015)
            async with runtime_pool(CORE, max_size=1) as pool:
                async with repo.support_transaction(pool, digest, "shop-a") as scope:
                    ticket = await repo.get_ticket(scope, id_)
                    pid = (
                        await (
                            await scope.conn.execute("SELECT pg_backend_pid() AS pid")
                        ).fetchone()
                    )["pid"]
                    with owner() as revoker, runtime() as observer:
                        with revoker.transaction():
                            revoker.execute(
                                REVOKE,
                                (digest,),
                            )
                            pending = asyncio.create_task(
                                repo.transition_ticket(
                                    scope, id_, ticket.revision, repo.StatusChange(status="closed")
                                )
                            )
                            try:
                                async with asyncio.timeout(0.85):
                                    while observer.execute(
                                        "SELECT wait_event_type FROM pg_stat_activity WHERE pid=%s",
                                        (pid,),
                                    ).fetchone() != ("Lock",):
                                        await asyncio.sleep(0.01)
                            except BaseException:
                                pending.cancel()
                                await asyncio.gather(pending, return_exceptions=True)
                                raise
                        with self.assertRaises(repo.AuthorityChanged):
                            await pending
                    self.assertEqual(await repo.get_ticket(scope, id_), ticket)
                    self.assertEqual(
                        (await repo.ticket_events(scope, id_))[-1].ticket_revision, ticket.revision
                    )
                    print(
                        f"REVOKE RACE: backend {pid} waited on the session row and denied dispatch"
                    )

        asyncio.run(sample())


if __name__ == "__main__":
    unittest.main(testRunner=unittest.TextTestRunner(stream=sys.stdout, verbosity=2))
