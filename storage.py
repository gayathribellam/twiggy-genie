"""Single-worker storage. Never reconnect halfway through a transaction."""

import os
import sqlite3
from contextlib import contextmanager

import psycopg

IntegrityErrors = (sqlite3.IntegrityError, psycopg.IntegrityError)


class Database:
    def __init__(self):
        path = os.getenv("GENIE_DB", "genie.db")
        self.url = None if path == ":memory:" else os.getenv("DATABASE_URL")
        self.in_transaction = False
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
        return psycopg.connect(self.url, autocommit=True, connect_timeout=5)

    def execute(self, sql, args=()):
        if self.url:
            if self.conn.closed and not self.in_transaction:
                self.conn = self.connect()
            sql = sql.replace("?", "%s")
        return self.conn.execute(sql, args)

    @contextmanager
    def transaction(self):
        if self.url and self.conn.closed:
            self.conn = self.connect()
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
