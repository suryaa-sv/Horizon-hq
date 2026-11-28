"""Database layer: connection handling, table creation and demo data."""

import os
import sqlite3

from flask import g
from werkzeug.security import generate_password_hash

DATABASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "horizon.db")
STARTING_LEAVE_BALANCE = 12   # every employee starts with 12 leave days

# Demo users created automatically on the first run:
# (username, password, full name, role, department)
DEMO_ACCOUNTS = [
    ("Cristiano07", "GOAT123", "Cristiano Ronaldo", "manager", "Operations"),
    ("Jude05", "RM05", "Jude Bellingham", "employee", "Engineering"),
    ("Fede08", "RM08", "Fede Valverde", "employee", "Design"),
]


def get_db():
    """One SQLite connection per request, stored on Flask's `g` object."""
    if "db" not in g:
        g.db = sqlite3.connect(DATABASE)
        g.db.row_factory = sqlite3.Row      # read columns by name: row["status"]
    return g.db


def close_db(exception=None):
    """Called automatically when a request ends."""
    connection = g.pop("db", None)
    if connection is not None:
        connection.close()


def init_db():
    """Create the tables (if missing) and seed the demo accounts once."""
    connection = sqlite3.connect(DATABASE)
    connection.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            username      TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            full_name     TEXT NOT NULL,
            role          TEXT NOT NULL CHECK (role IN ('employee', 'manager')),
            department    TEXT NOT NULL DEFAULT 'General',
            leave_balance INTEGER NOT NULL DEFAULT 12
        );

        CREATE TABLE IF NOT EXISTS leave_requests (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id      INTEGER NOT NULL REFERENCES users(id),
            from_date    TEXT NOT NULL,                 -- stored as YYYY-MM-DD
            to_date      TEXT NOT NULL,
            reason       TEXT NOT NULL,
            leave_type   TEXT NOT NULL DEFAULT 'Casual',
            leave_days   INTEGER NOT NULL,              -- working days (Sundays excluded)
            status       TEXT NOT NULL DEFAULT 'Pending'
                         CHECK (status IN ('Pending', 'Approved', 'Rejected', 'Cancelled')),
            manager_note TEXT NOT NULL DEFAULT '',
            created_at   TEXT NOT NULL
        );

        -- Consecutive failed logins per username (for the 3-attempt block)
        CREATE TABLE IF NOT EXISTS login_attempts (
            username     TEXT PRIMARY KEY,
            failed_count INTEGER NOT NULL DEFAULT 0
        );
        """
    )
    if connection.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0:
        for username, password, full_name, role, department in DEMO_ACCOUNTS:
            balance = STARTING_LEAVE_BALANCE if role == "employee" else 0
            connection.execute(
                "INSERT INTO users (username, password_hash, full_name, role, department, leave_balance) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (username, generate_password_hash(password), full_name, role, department, balance),
            )
    connection.commit()
    connection.close()


def init_app(app):
    """Hook the database into the Flask app."""
    app.teardown_appcontext(close_db)
    init_db()
