#!/usr/bin/env python3
"""Encrypted local backup/restore drill; never changes the source database.

Only the uniquely named reconx_restore_drill_* database created here is dropped.
Requires a quiescent source, PostgreSQL client tools, GPG and CREATEDB privileges.
The encrypted backup and ephemeral drill key are deleted after verification.
"""

import hashlib
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import time
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
import psycopg
from psycopg import sql
from app.core.config import get_settings


def fingerprint(connection):
    tables = connection.execute(
        "SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename"
    ).fetchall()
    manifest = []
    for (table,) in tables:
        count, digest = connection.execute(
            sql.SQL(
                "SELECT count(*), md5(coalesce(string_agg(h, '' ORDER BY h), '')) FROM (SELECT md5(row_to_json(t)::text) h FROM public.{} t) x"
            ).format(sql.Identifier(table))
        ).fetchone()
        manifest.append((table, count, digest))
    return (
        hashlib.sha256(json.dumps(manifest).encode()).hexdigest(),
        len(tables),
        sum(x[1] for x in manifest),
    )


def main():
    settings = get_settings()
    env = {
        **os.environ,
        "PGHOST": settings.postgres_host,
        "PGPORT": str(settings.postgres_port),
        "PGUSER": settings.postgres_user,
        "PGPASSWORD": settings.postgres_password.get_secret_value(),
        "PGDATABASE": settings.postgres_db,
    }
    parameters = dict(
        host=settings.postgres_host,
        port=settings.postgres_port,
        user=settings.postgres_user,
        password=settings.postgres_password.get_secret_value(),
    )
    target = "reconx_restore_drill_" + uuid4().hex
    start = time.monotonic()
    created = False
    try:
        with psycopg.connect(
            **parameters, dbname=settings.postgres_db, autocommit=True
        ) as source:
            before, table_count, row_count = fingerprint(source)
            source.execute(
                sql.SQL("CREATE DATABASE {} TEMPLATE template0").format(
                    sql.Identifier(target)
                )
            )
            created = True
            with tempfile.TemporaryDirectory(
                prefix="reconx-encrypted-drill-"
            ) as directory:
                encrypted = Path(directory) / "backup.gpg"
                key = secrets.token_urlsafe(48).encode()

                def gpg_args(decrypt=False):
                    read_fd, write_fd = os.pipe()
                    os.write(write_fd, key)
                    os.close(write_fd)
                    args = [
                        "gpg",
                        "--homedir",
                        directory,
                        "--batch",
                        "--yes",
                        "--pinentry-mode",
                        "loopback",
                        "--passphrase-fd",
                        str(read_fd),
                    ]
                    return read_fd, args + (
                        ["--decrypt", str(encrypted)]
                        if decrypt
                        else [
                            "--symmetric",
                            "--cipher-algo",
                            "AES256",
                            "--output",
                            str(encrypted),
                        ]
                    )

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
                fd, args = gpg_args()
                try:
                    encrypted_result = subprocess.run(
                        args,
                        stdin=dump.stdout,
                        pass_fds=(fd,),
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                finally:
                    os.close(fd)
                    dump.stdout.close()
                if dump.wait() != 0 or encrypted_result.returncode != 0:
                    raise RuntimeError("encrypted_backup_failed")
                os.chmod(encrypted, 0o600)
                backup_seconds = time.monotonic() - start
                restore_start = time.monotonic()
                fd, args = gpg_args(True)
                try:
                    decrypt = subprocess.Popen(
                        args,
                        pass_fds=(fd,),
                        stdout=subprocess.PIPE,
                        stderr=subprocess.DEVNULL,
                    )
                finally:
                    os.close(fd)
                restored = subprocess.run(
                    [
                        "pg_restore",
                        "--clean",
                        "--if-exists",
                        "--exit-on-error",
                        "--no-owner",
                        "--no-acl",
                        "--dbname",
                        target,
                    ],
                    env=env,
                    stdin=decrypt.stdout,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE,
                )
                decrypt.stdout.close()
                if restored.returncode != 0 or decrypt.wait() != 0:
                    raise RuntimeError(
                        "restore_failed; inspect PostgreSQL tooling and isolated database privileges"
                    )
                with psycopg.connect(**parameters, dbname=target) as destination:
                    after, restored_tables, restored_rows = fingerprint(destination)
                source_after, _, _ = fingerprint(source)
                if before != source_after:
                    raise RuntimeError("source_changed_during_drill_rerun_quiescent")
                if before != after:
                    raise RuntimeError("restored_content_mismatch")
                report = {
                    "scope": "local public schema; encrypted logical dump restored to isolated disposable database",
                    "result": "PASSED",
                    "tables": table_count,
                    "rows": row_count,
                    "content_sha256": before,
                    "backup_seconds": round(backup_seconds, 3),
                    "restore_and_verify_seconds": round(
                        time.monotonic() - restore_start, 3
                    ),
                    "total_seconds": round(time.monotonic() - start, 3),
                    "snapshot_rows_lost": 0,
                    "production_rpo_verified": False,
                    "pitr_verified": False,
                    "encryption": "GPG AES256; ephemeral key; ciphertext deleted after drill",
                }
                path = (
                    Path(__file__).resolve().parents[1]
                    / "reports/recovery/stage-12-drill.json"
                )
                path.write_text(json.dumps(report, indent=2) + "\n")
                print(json.dumps(report))
    finally:
        if created:
            with psycopg.connect(
                **parameters, dbname=settings.postgres_db, autocommit=True
            ) as connection:
                connection.execute(
                    sql.SQL("DROP DATABASE {} WITH (FORCE)").format(
                        sql.Identifier(target)
                    )
                )


if __name__ == "__main__":
    main()
