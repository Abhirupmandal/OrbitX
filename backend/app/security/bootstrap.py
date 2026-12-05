"""Secure initial ADMIN operator provisioning CLI (Phase 4C.1 §3).

Usage (from ``backend/``):
    python -m app.security.bootstrap --username admin
"""
from __future__ import annotations

import argparse
import getpass
import os
import sys

from sqlalchemy import select

from app.platform import orm
from app.platform.config import get_settings
from app.platform.db import get_engine, get_session_factory
from app.platform.events import utc_now_iso
from app.platform.ids import new_ulid
from app.security.auth import OperatorRole, hash_password


def bootstrap_admin(
    *,
    username: str,
    password: str,
    allow_additional: bool = False,
) -> str:
    """Create an initial ADMIN operator if none exists (or if allow_additional=True)."""
    if len(password) < 12:
        raise ValueError("bootstrap ADMIN password must be at least 12 characters")

    settings = get_settings()
    orm.Base.metadata.create_all(bind=get_engine(settings))
    factory = get_session_factory(settings)

    with factory() as session:
        existing_admin = session.execute(
            select(orm.OperatorRow).where(
                orm.OperatorRow.role == OperatorRole.ADMIN.value,
                orm.OperatorRow.is_active.is_(True),
            )
        ).scalars().first()
        if existing_admin is not None and not allow_additional:
            raise RuntimeError(
                "an active ADMIN operator already exists; pass --allow-additional to create another"
            )

        existing_user = session.execute(
            select(orm.OperatorRow).where(orm.OperatorRow.username == username)
        ).scalar_one_or_none()
        if existing_user is not None:
            raise RuntimeError(f"username '{username}' already exists")

        op_id = new_ulid()
        session.add(
            orm.OperatorRow(
                operator_id=op_id,
                username=username,
                password_hash=hash_password(password),
                role=OperatorRole.ADMIN.value,
                is_active=True,
                created_at=utc_now_iso(),
            )
        )
        session.commit()
        return op_id


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Provision initial ORBIT-X ADMIN operator.")
    parser.add_argument("--username", required=True, help="Admin username")
    parser.add_argument(
        "--allow-additional",
        action="store_true",
        help="Allow creating an additional ADMIN when one already exists.",
    )
    args = parser.parse_args(argv)

    password = os.environ.get("ORBITX_BOOTSTRAP_ADMIN_PASSWORD")
    if not password:
        password = getpass.getpass("Enter ADMIN password (min 12 chars): ")

    op_id = bootstrap_admin(
        username=args.username,
        password=password,
        allow_additional=args.allow_additional,
    )
    print(f"Created ADMIN operator '{args.username}' (operator_id={op_id})")
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
