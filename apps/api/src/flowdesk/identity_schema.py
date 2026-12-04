"""SQLAlchemy metadata for staff identity and tenant memberships."""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import ARRAY, UUID

metadata = sa.MetaData(schema="flowdesk_identity_data")
timestamp = sa.DateTime(timezone=True)


def times():
    return (
        sa.Column("created_at", timestamp, nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", timestamp, nullable=False, server_default=sa.func.now()),
    )


organizations = sa.Table(
    "organizations",
    metadata,
    sa.Column("id", UUID, primary_key=True),
    sa.Column("slug", sa.String(63), nullable=False, unique=True),
    sa.Column("name", sa.String(160), nullable=False),
    sa.Column("status", sa.String(12), nullable=False),
    sa.Column("timezone", sa.String(100), nullable=False),
    *times(),
    sa.CheckConstraint("slug ~ '^[a-z0-9]+(-[a-z0-9]+)*$'", name="org_slug"),
    sa.CheckConstraint("status IN ('active', 'suspended', 'archived')", name="org_status"),
    sa.CheckConstraint("length(btrim(name)) > 0 AND length(timezone) > 0", name="org_fields"),
)

users = sa.Table(
    "users",
    metadata,
    sa.Column("id", UUID, primary_key=True),
    sa.Column("email", sa.String(254), nullable=False, unique=True),
    sa.Column("password_hash", sa.Text, nullable=False),
    sa.Column("status", sa.String(12), nullable=False),
    *times(),
    sa.CheckConstraint(
        "email = lower(email COLLATE \"C\") AND email ~ '^[!-?A-~]+@[^@[:space:]]+$'",
        name="user_email",
    ),
    sa.CheckConstraint("password_hash LIKE '$argon2id$%'", name="user_password_hash"),
    sa.CheckConstraint("status IN ('active', 'disabled')", name="user_status"),
)

memberships = sa.Table(
    "organization_memberships",
    metadata,
    sa.Column("org_id", UUID, sa.ForeignKey(organizations.c.id), primary_key=True),
    sa.Column("id", UUID, primary_key=True),
    sa.Column("user_id", UUID, sa.ForeignKey(users.c.id), nullable=False),
    sa.Column("role", sa.String(16), nullable=False),
    sa.Column("grants", ARRAY(sa.Text), nullable=False, server_default="{}"),
    sa.Column("status", sa.String(12), nullable=False),
    sa.Column("permission_revision", sa.BigInteger, nullable=False, server_default="1"),
    *times(),
    sa.UniqueConstraint("org_id", "user_id"),
    sa.CheckConstraint("role IN ('administrator', 'support')", name="membership_role"),
    sa.CheckConstraint("status IN ('active', 'revoked')", name="membership_status"),
    sa.CheckConstraint(
        "cardinality(grants) <= 1 AND array_position(grants, NULL) IS NULL "
        "AND grants <@ ARRAY['members:read']::text[] "
        "AND (role = 'support' OR cardinality(grants) = 0)",
        name="membership_grants",
    ),
    sa.CheckConstraint("permission_revision > 0", name="membership_revision"),
)
sa.Index("memberships_by_user", memberships.c.user_id, memberships.c.status)

sessions = sa.Table(
    "sessions",
    metadata,
    sa.Column("id", UUID, primary_key=True),
    sa.Column("user_id", UUID, sa.ForeignKey(users.c.id), nullable=False),
    sa.Column("token_digest", sa.LargeBinary, nullable=False, unique=True),
    sa.Column("issued_at", timestamp, nullable=False),
    sa.Column("last_activity_at", timestamp, nullable=False),
    sa.Column("idle_expires_at", timestamp, nullable=False),
    sa.Column("absolute_expires_at", timestamp, nullable=False),
    sa.Column("revoked_at", timestamp),
    sa.CheckConstraint("octet_length(token_digest) = 32", name="session_digest"),
    sa.CheckConstraint(
        "issued_at <= last_activity_at AND last_activity_at <= idle_expires_at "
        "AND idle_expires_at <= absolute_expires_at AND issued_at < absolute_expires_at "
        "AND (revoked_at IS NULL OR revoked_at >= issued_at)",
        name="session_timeline",
    ),
)
sa.Index("sessions_by_user_expiry", sessions.c.user_id, sessions.c.absolute_expires_at)
