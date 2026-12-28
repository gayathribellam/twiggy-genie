"""Single-worker storage. Never reconnect halfway through a transaction."""

import os
import sqlite3
import time
from contextlib import contextmanager

import psycopg

IntegrityErrors = (sqlite3.IntegrityError, psycopg.IntegrityError)


class Database:
    def __init__(self):
        path = os.getenv("GENIE_DB", "genie.db")
        self.url = None if path == ":memory:" else os.getenv("DATABASE_URL")
        self.in_transaction = False
        self.last_check = time.monotonic()
        if self.url:
            self.conn = self.connect()
            self.execute("""CREATE TABLE IF NOT EXISTS users(
                id BIGSERIAL PRIMARY KEY, email TEXT UNIQUE, salt BYTEA, pw BYTEA, state TEXT)""")
            self.execute("""CREATE TABLE IF NOT EXISTS sessions(
                key TEXT PRIMARY KEY, uid BIGINT, expires DOUBLE PRECISION)""")
        else:
            self.conn = sqlite3.connect(
                path, isolation_level=None, check_same_thread=False
            )
            self.conn.executescript("""
                CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, email TEXT UNIQUE, salt BLOB, pw BLOB, state TEXT);
                CREATE TABLE IF NOT EXISTS sessions(key TEXT PRIMARY KEY, uid INTEGER, expires REAL);
            """)

    def connect(self):
        return psycopg.connect(
            self.url,
            autocommit=True,
            connect_timeout=15,
            keepalives_idle=30,
            keepalives_interval=5,
            keepalives_count=3,
        )

    def ensure_connected(self):
        # Probe after idle time before sending any writes. Only the probe can be retried.
        if not self.url or self.in_transaction:
            return
        now = time.monotonic()
        if self.conn.closed:
            self.conn = self.connect()
        elif now - self.last_check >= 30:
            try:
                self.conn.execute("SELECT 1").fetchone()
            except (psycopg.OperationalError, psycopg.InterfaceError):
                self.conn.close()
                self.conn = self.connect()
        self.last_check = now

    def execute(self, sql, args=()):
        if self.url:
            self.ensure_connected()
            sql = sql.replace("?", "%s")
        return self.conn.execute(sql, args)

    @contextmanager
    def transaction(self):
        self.ensure_connected()
        self.in_transaction = True
        try:
            if self.url:
                with self.conn.transaction():
                    yield
            else:
                with self.conn:
                    self.execute("BEGIN IMMEDIATE")
                    yield
        finally:
            self.in_transaction = False

    def locked_state(self, user):
        sql = "SELECT state FROM users WHERE id=?"
        if self.url:
            sql += " FOR UPDATE"
        return self.execute(sql, (user,)).fetchone()[0]
