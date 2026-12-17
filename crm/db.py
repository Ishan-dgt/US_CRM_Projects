"""SQLite access helpers. All queries are parameterised."""
import sqlite3

from flask import current_app, g


def connect(path):
    con = sqlite3.connect(path, timeout=10)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    return con


def get_db():
    if "db" not in g:
        g.db = connect(current_app.config["DATABASE"])
    return g.db


def query(sql, params=(), one=False):
    rows = get_db().execute(sql, params).fetchall()
    return (rows[0] if rows else None) if one else rows


def execute(sql, params=()):
    return get_db().execute(sql, params)


def commit():
    get_db().commit()


def close(_exc=None):
    con = g.pop("db", None)
    if con is not None:
        con.close()  # uncommitted work is rolled back


def init_app(app):
    app.teardown_appcontext(close)
