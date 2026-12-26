"""Temporary maintenance entry point. No public mutation or migration endpoint."""

import asyncio
import os
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

import psycopg
from fastapi import FastAPI
from fastapi.responses import PlainTextResponse

source = os.getenv("DATABASE_URL")
target = os.getenv("NEON_DATABASE_URL")
phase = "draining"


def transfer():
    if not source or not target or not urlsplit(target).hostname.endswith(".neon.tech"):
        raise ValueError("Missing migration configuration")
    if urlsplit(source).hostname.endswith(".neon.tech"):
        raise ValueError("Already switched")
    with (
        psycopg.connect(source, connect_timeout=15) as src,
        psycopg.connect(target, connect_timeout=20, sslmode="require") as dst,
    ):
        src.execute("SET LOCAL lock_timeout='10s'")
        src.execute("LOCK TABLE users,sessions IN SHARE MODE")
        if src.execute(
            "SELECT count(*) FROM pg_stat_activity WHERE datname=current_database() "
            "AND usename=current_user AND pid<>pg_backend_pid() "
            "AND backend_type='client backend' AND application_name=''"
        ).fetchone()[0]:
            raise RuntimeError("Source still in use")
        dst.execute(
            "CREATE TABLE users(id BIGSERIAL PRIMARY KEY, email TEXT UNIQUE, salt BYTEA, pw BYTEA, state TEXT)"
        )
        dst.execute(
            "CREATE TABLE sessions(key TEXT PRIMARY KEY, uid BIGINT, expires DOUBLE PRECISION)"
        )
        for table, cols, key in [
            ("users", "id,email,salt,pw,state", "id"),
            ("sessions", "key,uid,expires", "key"),
        ]:
            query = f'SELECT {cols} FROM {table} ORDER BY {key}::text COLLATE "C"'
            with (
                src.cursor().copy(f"COPY ({query}) TO STDOUT") as reader,
                dst.cursor().copy(f"COPY {table} ({cols}) FROM STDIN") as writer,
            ):
                for block in reader:
                    writer.write(block)
            if src.execute(query).fetchall() != dst.execute(query).fetchall():
                raise ValueError("Verification failed")
        last, used = src.execute(
            "SELECT last_value,is_called FROM users_id_seq"
        ).fetchone()
        dst.execute("SELECT setval('users_id_seq',%s,%s)", (last, used))
        dst.execute(
            "CREATE TABLE migration_receipt (copied_at timestamptz, users_count bigint, sessions_count bigint)"
        )
        dst.execute(
            "INSERT INTO migration_receipt SELECT now(), (SELECT count(*) FROM users), (SELECT count(*) FROM sessions)"
        )


async def migrate():
    global phase
    await asyncio.sleep(75)
    for _ in range(5):
        try:
            phase = "copying"
            await asyncio.to_thread(transfer)
            phase = "verified"
            return
        except RuntimeError:
            phase = "draining"
            await asyncio.sleep(12)
        except (psycopg.Error, ValueError, OSError) as err:
            phase = type(err).__name__
            return
    phase = "busy"


@asynccontextmanager
async def lifespan(app):
    job = asyncio.create_task(migrate())
    try:
        yield
    finally:
        job.cancel()


app = FastAPI(lifespan=lifespan)


@app.api_route("/livez", methods=["GET", "HEAD"])
@app.api_route("/healthz", methods=["GET", "HEAD"])
async def health():
    return {
        "status": "maintenance",
        "phase": phase,
        "revision": os.getenv("RENDER_GIT_COMMIT", "")[:12],
    }


@app.api_route("/{path:path}", methods=["GET", "HEAD", "POST", "PUT", "DELETE"])
async def pause(path: str):
    return PlainTextResponse(
        "Twiggy Genie is moving databases. Please retry in a few minutes.",
        status_code=503,
        headers={"Retry-After": "120"},
    )


if not target or source == target:
    from server import app
