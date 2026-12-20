"""Private, memory-only logical projections over an admitted namespace read."""

from __future__ import annotations

import math
import re
import sqlite3
import time
from typing import TYPE_CHECKING

from castle import namespace as n
from castle import tables as t

if TYPE_CHECKING:
    from castle.namespace_store import NamespaceHandle

_SQL_BYTES = 65536
_PARAMETERS = 1000
_PARAMETER_BYTES = 1024 * 1024
_RESULT_BYTES = 16 * 1024 * 1024
_RESULT_COLUMNS = 1024
_ROWS = 1000
_VISITS = 100000
_STEPS = 2000000
_SECONDS = 1.0
_LOWER = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")
_FUNCTIONS = frozenset(
    "abs avg coalesce count glob ifnull instr length like lower ltrim max min nullif "
    "replace round rtrim substr substring sum total trim upper".split()
)


def _quoted(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def _scalar(value: object) -> int:
    if value is None:
        return 16
    if type(value) is int and -(1 << 63) <= value < (1 << 63):
        return 16
    if type(value) is float and math.isfinite(value):
        return 16
    if type(value) is str:
        if len(value) > _PARAMETER_BYTES:
            n._refuse("namespace-limit-exceeded")
        n._string(value)
        return 16 + len(value.encode("utf-8"))
    n._refuse()


class _Budget:
    """One query's measured source visits, VM instructions and callback refusal."""

    def __init__(self) -> None:
        self.visits = 0
        self.steps = 0
        self.deadline = time.monotonic() + _SECONDS
        self.error: str | None = None
        self.raw: str | None = None
        self.cells: dict = {}

    def expired(self) -> bool:
        if self.error is None and time.monotonic() >= self.deadline:
            self.error = "namespace-limit-exceeded"
        return self.error is not None

    def progress(self) -> int:
        self.steps += 1
        if self.error is None and self.steps > _STEPS:
            self.error = "namespace-limit-exceeded"
        return int(self.error is not None or (self.steps % 100 == 0 and self.expired()))

    def visit(self, row_id: str) -> int:
        self.visits += 1
        if self.error is None and self.visits > _VISITS:
            self.error = "namespace-limit-exceeded"
        if self.expired():
            raise ValueError("query refused")
        return 1

    def cell(self, raw: str | None, column: str) -> t.QueryValue:
        if raw is None:
            return None  # Tombstones remain excluded independently of expression order.
        try:
            if raw != self.raw:
                self.cells = n._decode(raw, limit=t.MAX_ROW_BYTES)
                self.raw = raw
            value = self.cells[column]
            if type(value) is bool:
                return int(value)
            if type(value) not in (str, int, type(None)):
                n._refuse("namespace-format-unsupported")
            _scalar(value)
            return value
        except n.NamespaceError as error:
            self.error = error.code
        except (KeyError, TypeError):
            self.error = "namespace-format-unsupported"
        raise ValueError("query refused")


def _query(
    handle: NamespaceHandle,
    statement: str,
    parameters: tuple[t.QueryValue, ...],
    tables: dict[str, str],
    max_rows: int,
) -> t.QueryResult:
    if type(statement) is not str or type(parameters) is not tuple or type(tables) is not dict:
        n._refuse()
    if (
        len(statement) > _SQL_BYTES
        or len(parameters) > _PARAMETERS
        or len(tables) > t.MAX_QUERY_TABLES
    ):
        n._refuse("namespace-limit-exceeded")
    n._string(statement)
    if len(statement.encode()) > _SQL_BYTES:
        n._refuse("namespace-limit-exceeded")
    if not tables or re.match(r"\s*(SELECT|WITH)\b", statement, re.I | re.ASCII) is None:
        n._refuse()
    if type(max_rows) is not int or not 1 <= max_rows <= _ROWS:
        n._refuse("namespace-limit-exceeded")
    parameter_bytes = 0
    for value in parameters:
        parameter_bytes += _scalar(value)
        if parameter_bytes > _PARAMETER_BYTES:
            n._refuse("namespace-limit-exceeded")
    bindings = tuple(tables.items())
    aliases = set()
    descriptions = []
    for alias, identity in bindings:
        if (
            type(alias) is not str
            or re.fullmatch(r"[a-zA-Z_][a-zA-Z_0-9]{0,62}", alias) is None
            or alias.lower().startswith("sqlite_")
            or alias.lower() in aliases
        ):
            n._refuse()
        aliases.add(alias.lower())
        descriptions.append((alias, t._table(handle, identity)))
    budget = _Budget()
    private: dict[str, str] = {}
    connection = None
    cursor = None
    error_code = None
    result = None
    stage = "setup"
    try:
        connection = sqlite3.connect(
            (handle.root / "namespace.sqlite").as_uri() + "?mode=ro",
            uri=True,
            isolation_level=None,
            timeout=0,
            cached_statements=0,
        )
        stage = "capability"
        connection.execute("PRAGMA temp_store=MEMORY")
        if connection.execute("PRAGMA temp_store").fetchone() != (2,) or connection.execute(
            "SELECT sqlite_compileoption_used('TEMP_STORE=0')"
        ).fetchone() != (0,):
            n._refuse("namespace-protection-unsupported")
        stage = "setup"
        connection.execute("BEGIN")
        connection.execute("SELECT 1 FROM main.namespace").fetchone()
        connection.create_function("_castle_cell", 2, budget.cell)
        connection.create_function("_castle_visit", 1, budget.visit)
        serial = 0
        for alias, table in descriptions:
            while True:
                inner = f"__castle_query_{serial}"
                serial += 1
                if inner not in statement.lower() and inner not in aliases and inner not in private:
                    break
            private[inner] = alias.lower()
            columns = []
            occupied = {c.name.translate(_LOWER) for c in table.columns}
            for column in table.columns:
                # SQL string literals and identifiers have different escaping rules.
                key = "'" + column.name.replace("'", "''") + "'"
                columns.append(f"_castle_cell(cells,{key}) AS {_quoted(column.name)}")
            for name, source in (
                ("__row_id", "row_id"),
                ("__version", "version"),
                ("__inserted", "inserted"),
            ):
                while name in occupied:
                    name = "_" + name
                occupied.add(name)
                columns.append(f"{source} AS {_quoted(name)}")
            connection.execute(
                f"CREATE TEMP VIEW {_quoted(inner)} AS SELECT {','.join(columns)} "
                f"FROM main.live_rows WHERE table_id='{table.table_id}' "
                "AND _castle_visit(row_id) AND cells IS NOT NULL"
            )
            connection.execute(
                f"CREATE TEMP VIEW {_quoted(alias)} AS SELECT * FROM {_quoted(inner)}"
            )
        connection.execute("PRAGMA query_only=ON")
        for category, limit in (
            (sqlite3.SQLITE_LIMIT_SQL_LENGTH, _SQL_BYTES),
            (sqlite3.SQLITE_LIMIT_LENGTH, t.MAX_ROW_BYTES),
            (sqlite3.SQLITE_LIMIT_COLUMN, _RESULT_COLUMNS),
            (sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, _PARAMETERS),
            (sqlite3.SQLITE_LIMIT_EXPR_DEPTH, 100),
            (sqlite3.SQLITE_LIMIT_COMPOUND_SELECT, 50),
            (sqlite3.SQLITE_LIMIT_LIKE_PATTERN_LENGTH, 256),
            (sqlite3.SQLITE_LIMIT_VDBE_OP, _STEPS),
        ):
            connection.setlimit(category, limit)

        def authorize(action, first, second, database, origin):
            if action == sqlite3.SQLITE_SELECT:
                return sqlite3.SQLITE_OK
            if action == sqlite3.SQLITE_READ:
                if database == "main" and first == "live_rows" and origin in private:
                    if second in {"table_id", "row_id", "version", "inserted", "cells"}:
                        return sqlite3.SQLITE_OK
                if database == "temp":
                    key = first.lower()
                    if key in aliases or private.get(key) == (origin or "").lower():
                        return sqlite3.SQLITE_OK
            if action == sqlite3.SQLITE_FUNCTION:
                if (second or "").lower() in _FUNCTIONS or (
                    second in {"_castle_cell", "_castle_visit"} and origin in private
                ):
                    return sqlite3.SQLITE_OK
            return sqlite3.SQLITE_DENY

        connection.set_authorizer(authorize)
        connection.set_progress_handler(budget.progress, 1)
        stage = "query"
        cursor = connection.execute(statement, parameters)
        columns = tuple(item[0] for item in cursor.description)
        charged = sum(16 + len(label.encode()) for label in columns)
        rows = []
        for record in cursor:
            charged += 32 + sum(_scalar(value) for value in record)
            if len(rows) >= max_rows or charged > _RESULT_BYTES or budget.expired():
                n._refuse("namespace-limit-exceeded")
            rows.append(record)
        if budget.expired():
            n._refuse(budget.error)
        result = t.QueryResult(columns, tuple(rows))
    except MemoryError:
        # SQLite reports its prepared-program allocation ceiling this way too.
        error_code = "namespace-limit-exceeded"
    except sqlite3.NotSupportedError:
        error_code = "namespace-protection-unsupported"
    except sqlite3.Error as error:
        code = getattr(error, "sqlite_errorcode", 0) or 0
        if code & 0xFF in {sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB}:
            error_code = "namespace-storage-recovery-required"
        elif code & 0xFF in {sqlite3.SQLITE_IOERR, sqlite3.SQLITE_FULL, sqlite3.SQLITE_CANTOPEN}:
            error_code = "namespace-io-failed"
        elif budget.error:
            error_code = budget.error
        elif code & 0xFF in {sqlite3.SQLITE_TOOBIG, sqlite3.SQLITE_NOMEM}:
            error_code = "namespace-limit-exceeded"
        elif stage == "capability" and code & 0xFF == sqlite3.SQLITE_ERROR:
            error_code = "namespace-protection-unsupported"
        else:
            error_code = "namespace-request-invalid" if stage == "query" else "namespace-io-failed"
    finally:
        try:
            if cursor is not None:
                cursor.close()
        finally:
            if connection is not None:
                # Finalize the statement before close_v2, even if a traceback survives.
                connection.set_authorizer(None)
                connection.set_progress_handler(None, 0)
                connection.close()
    if error_code is not None:
        n._refuse(error_code)
    assert result is not None
    return result
