"""Operator-only tenant provisioning. Does not generate credentials or select an HTTP tenant."""

import argparse
from sqlalchemy.orm import Session
from app.database.session import get_engine
from app.schemas.tenant import TenantCreate
from app.services.persistence import provision_tenant


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    provision = commands.add_parser("provision-tenant")
    provision.add_argument("--slug", required=True)
    provision.add_argument("--name", required=True)
    args = parser.parse_args()
    with Session(get_engine()) as db:
        tenant = provision_tenant(
            db, TenantCreate(slug=args.slug, display_name=args.name), "local-operator"
        )
        identifier = tenant.id
        db.commit()
        print(identifier)


if __name__ == "__main__":
    main()
