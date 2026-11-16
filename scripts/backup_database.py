#!/usr/bin/env python3
"""Encrypt a logical backup directly to an operator-provisioned GPG recipient.

No plaintext dump or private decryption key is written. This is not PITR.
Usage: backend/.venv/bin/python scripts/backup_database.py /private/path/backup.gpg
Required: RECONX_BACKUP_RECIPIENT (full public-key fingerprint), GPG_HOMEDIR.
"""

import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.core.config import get_settings


def main():
    if len(sys.argv) != 2:
        raise SystemExit("Provide a new encrypted backup output path")
    recipient = os.environ.get("RECONX_BACKUP_RECIPIENT", "")
    if not re.fullmatch(r"[A-Fa-f0-9]{40}|[A-Fa-f0-9]{64}", recipient):
        raise SystemExit("A full GPG recipient fingerprint is required")
    homedir = Path(os.environ["GPG_HOMEDIR"]).resolve()
    if homedir.stat().st_mode & 0o077:
        raise SystemExit("GPG home must be private (0700)")
    target = Path(sys.argv[1]).resolve()
    settings = get_settings()
    env = {
        **os.environ,
        "PGHOST": settings.postgres_host,
        "PGPORT": str(settings.postgres_port),
        "PGUSER": settings.postgres_user,
        "PGPASSWORD": settings.postgres_password.get_secret_value(),
        "PGDATABASE": settings.postgres_db,
    }
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "wb") as output:
            dump = subprocess.Popen(
                [
                    "pg_dump",
                    "--format=custom",
                    "--schema=public",
                    "--no-owner",
                    "--no-acl",
                ],
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
            )
            encrypted = subprocess.run(
                [
                    "gpg",
                    "--homedir",
                    str(homedir),
                    "--batch",
                    "--trust-model",
                    "always",
                    "--encrypt",
                    "--recipient",
                    recipient,
                ],
                stdin=dump.stdout,
                stdout=output,
                stderr=subprocess.DEVNULL,
            )
            dump.stdout.close()
            if dump.wait() != 0 or encrypted.returncode != 0:
                raise RuntimeError("Encrypted backup failed")
            output.flush()
            os.fsync(output.fileno())
    except BaseException:
        target.unlink(missing_ok=True)
        raise
    digest = hashlib.sha256()
    with target.open("rb") as backup:
        for chunk in iter(lambda: backup.read(1024 * 1024), b""):
            digest.update(chunk)
    print(
        json.dumps(
            {
                "result": "encrypted_backup_created",
                "sha256": digest.hexdigest(),
                "bytes": target.stat().st_size,
                "scope": "public logical snapshot; not PITR",
            }
        )
    )


if __name__ == "__main__":
    main()
