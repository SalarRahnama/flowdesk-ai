"""Provision global staff and first administrators through the migration operator."""

import argparse
import getpass
import os
import sys
import warnings
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import text
from sqlalchemy.dialects.postgresql import insert

from .identity_schema import memberships, organizations, users
from .migrate import owner_engine
from .staff_security import PASSWORDS, SLUG, normalize_email

FIXTURE_ACCOUNTS = (
    "admin-a",
    "agent-a",
    "admin-b",
    "agent-b",
    "shared",
    "disabled",
    "revoked",
)


def fixture_id(value: int) -> UUID:
    return UUID(int=value)


def seed(conn, password: str):
    for offset, slug in enumerate(("shop-a", "shop-b"), 101):
        conn.execute(
            insert(organizations)
            .values(
                id=fixture_id(offset),
                slug=slug,
                name=f"Synthetic shop {slug[-1].upper()}",
                timezone="UTC",
                status="active",
            )
            .on_conflict_do_nothing(index_elements=["id"])
        )
    for index, name in enumerate(FIXTURE_ACCOUNTS, 201):
        conn.execute(
            insert(users)
            .values(
                id=fixture_id(index),
                email=f"{name}@flowdesk.test",
                password_hash=PASSWORDS.hash(password),
                status="disabled" if name == "disabled" else "active",
            )
            .on_conflict_do_nothing(index_elements=["id"])
        )
    for org, member, user, role, status in (
        (101, 301, 201, "administrator", "active"),
        (101, 302, 202, "support", "active"),
        (102, 301, 203, "administrator", "active"),
        (102, 302, 204, "support", "active"),
        (101, 303, 205, "administrator", "active"),
        (102, 303, 205, "support", "active"),
        (101, 304, 206, "support", "active"),
        (101, 305, 207, "support", "revoked"),
    ):
        conn.execute(
            insert(memberships)
            .values(
                org_id=fixture_id(org),
                id=fixture_id(member),
                user_id=fixture_id(user),
                role=role,
                status=status,
            )
            .on_conflict_do_nothing(index_elements=["org_id", "id"])
        )


def protected_password(from_stdin: bool = False) -> str:
    if from_stdin:
        password = sys.stdin.readline(130).rstrip("\r\n")
    else:
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            password = getpass.getpass("Staff password: ")
            if password != getpass.getpass("Confirm password: "):
                raise ValueError("password confirmation does not match")
    if not 15 <= len(password) <= 128:
        raise ValueError("password must be 15–128 characters")
    return password


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    first = sub.add_parser("first-admin")
    first.add_argument("slug")
    first.add_argument("name")
    first.add_argument("email")
    first.add_argument("--timezone", default="UTC")
    user = sub.add_parser("provision-user")
    user.add_argument("email")
    fixture = sub.add_parser("seed")
    fixture.add_argument("--test-password-stdin", action="store_true")
    intake = sub.add_parser("intake")
    intake.add_argument("slug")
    intake.add_argument("setting", choices=("enable", "disable"))
    args = parser.parse_args()
    try:
        mode = os.environ.get("FLOWDESK_AUTH_MODE")
        if args.action == "intake":
            if len(args.slug) > 63 or not SLUG.fullmatch(args.slug):
                raise ValueError("invalid organization slug")
            with owner_engine().begin() as conn:
                conn.execute(text("SET LOCAL ROLE flowdesk_schema_owner"))
                changed = conn.execute(
                    text(
                        "UPDATE flowdesk_identity_data.organizations SET intake_enabled=:enabled "
                        "WHERE slug=:slug"
                    ),
                    {"enabled": args.setting == "enable", "slug": args.slug},
                )
                if changed.rowcount != 1:
                    raise ValueError("unknown organization")
            print(f"Public intake setting applied ({args.setting})")
            return
        if args.action == "seed" and (
            mode not in {"development", "test"} or (args.test_password_stdin and mode != "test")
        ):
            raise ValueError("synthetic fixture is restricted to development or test")
        if args.action == "first-admin":
            if (
                len(args.slug) > 63
                or not SLUG.fullmatch(args.slug)
                or not 1 <= len(args.name.strip()) <= 160
            ):
                raise ValueError("invalid organization fields")
            # UTC is shipped with PostgreSQL and available even without host tzdata.
            if args.timezone != "UTC":
                ZoneInfo(args.timezone)
        password = protected_password(getattr(args, "test_password_stdin", False))
        with owner_engine().begin() as conn:
            conn.execute(text("SET LOCAL ROLE flowdesk_schema_owner"))
            if args.action == "seed":
                seed(conn, password)
            else:
                user_id = conn.scalar(
                    insert(users)
                    .values(
                        id=uuid4(),
                        email=normalize_email(args.email),
                        password_hash=PASSWORDS.hash(password),
                        status="active",
                    )
                    .returning(users.c.id)
                )
                if args.action == "first-admin":
                    org = conn.scalar(
                        insert(organizations)
                        .values(
                            id=uuid4(),
                            slug=args.slug,
                            name=args.name.strip(),
                            timezone=args.timezone,
                            status="active",
                        )
                        .returning(organizations.c.id)
                    )
                    conn.execute(
                        insert(memberships).values(
                            org_id=org,
                            id=uuid4(),
                            user_id=user_id,
                            role="administrator",
                            status="active",
                        )
                    )
                print(f"Staff account id: {user_id}")
        print("Staff provisioning complete")
    except (ValueError, ZoneInfoNotFoundError, getpass.GetPassWarning, EOFError) as exc:
        # These are operator input errors and carry no credential material.
        raise SystemExit(f"Staff provisioning rejected ({type(exc).__name__})") from None
    except Exception as exc:
        raise SystemExit(f"Staff provisioning failed ({type(exc).__name__})") from None


if __name__ == "__main__":
    main()
