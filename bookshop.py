"""Rehearse a two-book price migration in disposable SQLite databases."""

from dataclasses import dataclass
from decimal import Decimal
import re
import sqlite3


# This small lab can rebuild precisely one schema. Refuse unplanned objects
# rather than silently dropping an index, trigger or constraint with the table.
SOURCE_DDL = "CREATE TABLE books (id TEXT, price TEXT, currency TEXT)"
COPY_DDL = ("CREATE TABLE books (id TEXT PRIMARY KEY, cents INTEGER NOT NULL,"
            " currency TEXT NOT NULL)")


def _reject_temporary_objects(db):
    # A temporary table or view can shadow books. SQLite backup copies only main.
    if db.execute("SELECT 1 FROM temp.sqlite_master LIMIT 1").fetchone():
        raise ValueError("remove temporary objects before continuing")


def _schema(db):
    _reject_temporary_objects(db)
    return tuple(db.execute("SELECT type, name, sql FROM main.sqlite_master ORDER BY type, name"))


def _memory_db():
    # Keep transaction boundaries explicit across the sqlite3 default change.
    options = {}
    if hasattr(sqlite3, "LEGACY_TRANSACTION_CONTROL"):
        options["autocommit"] = sqlite3.LEGACY_TRANSACTION_CONTROL
    return sqlite3.connect(":memory:", **options)


def new_shop():
    db = _memory_db()
    with db:
        db.execute("PRAGMA user_version = 1")
        db.execute(SOURCE_DDL)
        db.executemany(
            "INSERT INTO books VALUES (?, ?, ?)",
            [("A", "12.95", "EUR"), ("B", "0.05", "EUR")],
        )
    return db


def snapshot(db):
    schema = _schema(db)
    version = db.execute("PRAGMA user_version").fetchone()[0]
    return version, schema, tuple(db.execute("SELECT * FROM books ORDER BY id"))


@dataclass(frozen=True)
class Plan:
    source: tuple
    records: tuple


def prepare(db, *, validate=False, simulate=False):
    if not isinstance(validate, bool) or not isinstance(simulate, bool) or validate == simulate:
        raise ValueError("choose exactly one mode")
    state = snapshot(db)
    version, schema, rows = state
    if version != 1:
        raise ValueError("expected version 1")
    columns = tuple(row[1] for row in db.execute("PRAGMA table_info(books)"))
    if columns != ("id", "price", "currency"):
        raise ValueError("unexpected source columns")
    if schema != (("table", "books", SOURCE_DDL),):
        raise ValueError("unsupported source schema")
    if not rows or len({key for key, _, _ in rows}) != len(rows):
        raise ValueError("missing books or duplicate IDs")
    for key, price, currency in rows:
        if not isinstance(key, str) or not key.strip() or currency != "EUR":
            raise ValueError("expected a book ID and EUR")
        if not isinstance(price, str) or not re.fullmatch(r"[0-9]{1,12}\.[0-9]{2}", price):
            raise ValueError("expected a two-decimal price")
    if simulate:
        # Validated two-place prices can be read directly as integer cents.
        return Plan(state, tuple((key, int(price.replace(".", "")), currency)
                                 for key, price, currency in rows))


def migrate_copy(db, plan, *, approved=False):
    if approved is not True:
        raise ValueError("approve the disposable copy first")
    if db.in_transaction:
        raise ValueError("finish pending changes before copying")
    _reject_temporary_objects(db)
    copy = _memory_db()
    try:
        db.backup(copy)
        if prepare(copy, simulate=True) != plan:
            raise ValueError("stale or changed plan")
        with copy:
            copy.execute("BEGIN")
            copy.execute("DROP TABLE books")
            copy.execute(COPY_DDL)
            copy.executemany("INSERT INTO books VALUES (?, ?, ?)", plan.records)
            copy.execute("PRAGMA user_version = 2")
        return copy
    except BaseException:
        copy.close()
        raise


def cart(db, reader):
    """Read one copy of each title, deliberately supporting one faulty reader."""
    if reader not in ("cents", "euros"):
        raise ValueError("unknown reader")
    _reject_temporary_objects(db)
    total = 0
    for key in ("A", "B"):
        rows = db.execute("SELECT cents FROM books WHERE id = ?", (key,)).fetchall()
        if len(rows) != 1 or not isinstance(rows[0][0], int):
            return None
        total += rows[0][0]
    return Decimal(total) / (100 if reader == "cents" else 1)


def check_release(db, reader):
    if db.in_transaction:
        raise ValueError("finish pending changes before review")
    if _schema(db) != (("index", "sqlite_autoindex_books_1", None),
                       ("table", "books", COPY_DDL)):
        raise ValueError("unsupported copy schema")
    # Hand-calculated reference values, independent of the converter and cart.
    expected = (("A", 1295, "integer", "EUR"), ("B", 5, "integer", "EUR"))
    version = db.execute("PRAGMA user_version").fetchone()[0]
    actual = tuple(db.execute("SELECT id, cents, typeof(cents), currency FROM books ORDER BY id"))
    records_ok = version == 2 and actual == expected
    amount = cart(db, reader)
    return {
        "version": version,
        "records": actual,
        "records_ok": records_ok,
        "cart_eur": None if amount is None else format(amount, ".2f"),
        "release": records_ok and amount == Decimal("13.00"),
    }
