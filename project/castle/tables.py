"""Live, current-value tables under the local namespace's existing coordinator."""

from __future__ import annotations

import hashlib
import sqlite3
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any, Literal

from castle import namespace as n

if TYPE_CHECKING:
    from castle.namespace_store import NamespaceHandle

type Cell = str | int | bool | None
type QueryValue = str | int | float | None
MAX_COLUMNS = 256
MAX_ROW_BYTES = 1024 * 1024
MAX_QUERY_TABLES = 16


@dataclass(frozen=True)
class QueryResult:
    """A complete relational result, including labels when no rows match."""

    columns: tuple[str, ...]
    rows: tuple[tuple[QueryValue, ...], ...]


def query(
    handle: NamespaceHandle,
    statement: str,
    parameters: tuple[QueryValue, ...] = (),
    *,
    tables: dict[str, str],
    max_rows: int = 1000,
) -> QueryResult:
    """Read explicitly bound live tables in one bounded committed snapshot.

    Use anonymous ? parameters. Budget exhaustion refuses the entire result.
    See the package README for metadata collision rules and execution limits.
    """
    from castle.table_query import _query

    with _read(handle):
        return _query(handle, statement, parameters, tables, max_rows)


@dataclass(frozen=True)
class Column:
    """A name is the permanent key within this fixed schema."""

    name: str
    kind: Literal["text", "integer", "boolean"] = "text"
    nullable: bool = False


@dataclass(frozen=True)
class Table:
    namespace_id: str
    table_id: str
    columns: tuple[Column, ...]
    searchable: tuple[str, ...]
    schema_revision: int
    sequence: int
    generation: str
    changed_ms: int


@dataclass(frozen=True)
class Attachment:
    """An exact file entry and content binding, independent of its current path."""

    entry_id: str
    cas_id: str


@dataclass(frozen=True)
class Row:
    table_id: str
    row_id: str
    version: int
    inserted: int
    sequence: int
    changed_ms: int
    values: dict[str, Cell]
    attachments: tuple[Attachment, ...]


@dataclass(frozen=True)
class RowWrite:
    table_id: str
    schema_revision: int
    operation_id: str
    kind: Literal["insert", "update", "erase", "select-columns"]
    row_id: str | None = None
    if_version: int | None = None
    values: dict[str, Cell] = field(default_factory=dict)
    attachments: tuple[Attachment, ...] = ()
    searchable: tuple[str, ...] | None = None


@dataclass(frozen=True)
class RowReceipt:
    namespace_id: str
    operation_id: str
    table_id: str | None
    row_id: str | None
    version: int | None
    sequence: int | None
    schema_revision: int | None
    kind: str | None
    redacted: bool = False


@dataclass(frozen=True)
class Eq:
    column: str
    value: Cell


@dataclass(frozen=True)
class RowCursor:
    table_id: str
    generation: str
    schema_revision: int
    sequence: int
    predicate_digest: str
    inserted: int


@dataclass(frozen=True)
class RowPage:
    table: Table
    rows: tuple[Row, ...]
    after: RowCursor | None


@dataclass(frozen=True)
class RowChange:
    """Retirement carries a one-way key so an index can discard the previous projection."""

    key: str
    sequence: int
    changed_ms: int
    row: Row | None


@dataclass(frozen=True)
class ChangePage:
    table: Table
    changes: tuple[RowChange, ...]
    through: int


# SQL belongs to the same transaction, durability regime and replacement image as entries.
_TABLES = {
    "live_tables": (
        "CREATE TABLE live_tables (table_id TEXT PRIMARY KEY REFERENCES entries(entry_id), "
        "columns_json TEXT NOT NULL, searchable TEXT NOT NULL, schema_revision INTEGER NOT NULL, "
        "sequence INTEGER NOT NULL, changed_ms INTEGER NOT NULL)"
    ),
    "live_rows": (
        "CREATE TABLE live_rows (table_id TEXT REFERENCES live_tables(table_id), "
        "row_id TEXT, version INTEGER NOT NULL, inserted INTEGER NOT NULL, "
        "sequence INTEGER NOT NULL, changed_ms INTEGER NOT NULL, cells TEXT, "
        "PRIMARY KEY(table_id,row_id), UNIQUE(table_id,inserted), UNIQUE(table_id,sequence)) "
        "WITHOUT ROWID"
    ),
    "row_links": (
        "CREATE TABLE row_links (table_id TEXT, row_id TEXT, "
        "file_id TEXT REFERENCES entries(entry_id), cas_id TEXT NOT NULL, "
        "PRIMARY KEY(table_id,row_id,file_id), "
        "FOREIGN KEY(table_id,row_id) REFERENCES live_rows(table_id,row_id)) WITHOUT ROWID"
    ),
    "row_receipts": (
        "CREATE TABLE row_receipts (operation_id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, "
        "table_id TEXT REFERENCES live_tables(table_id), row_id TEXT, version INTEGER, "
        "sequence INTEGER, schema_revision INTEGER, kind TEXT)"
    ),
    "row_releases": (
        "CREATE TABLE row_releases (operation_id TEXT REFERENCES row_receipts(operation_id), "
        "file_id TEXT REFERENCES entries(entry_id), PRIMARY KEY(operation_id,file_id)) "
        "WITHOUT ROWID"
    ),
}
_INDEXES = {
    "released_file": "CREATE INDEX released_file ON row_releases(file_id)",
    "linked_file": "CREATE INDEX linked_file ON row_links(file_id)",
    "row_replays": "CREATE INDEX row_replays ON row_receipts(table_id,row_id)",
}


def _enable(db: sqlite3.Connection) -> None:
    if db.execute("PRAGMA secure_delete=ON").fetchone() != (1,):
        n._refuse("namespace-protection-unsupported")
    db.execute("PRAGMA temp_store=MEMORY")


def _install(db: sqlite3.Connection) -> None:
    for sql in (*_TABLES.values(), *_INDEXES.values()):
        db.execute(sql)


def _enabled(db: sqlite3.Connection) -> bool:
    return db.execute("SELECT 1 FROM sqlite_master WHERE name='live_tables'").fetchone() is not None


def _reserved(db: sqlite3.Connection, identity: str) -> bool:
    return (
        _enabled(db)
        and db.execute("SELECT 1 FROM row_receipts WHERE operation_id=?", (identity,)).fetchone()
        is not None
    )


def _now() -> int:
    return time.time_ns() // 1_000_000


def _selection(columns: tuple[Column, ...], selected: list[str]) -> tuple[str, ...]:
    if not isinstance(selected, list) or not all(isinstance(k, str) for k in selected):
        n._refuse()
    keys = set(selected)
    ordered = tuple(c.name for c in columns if c.kind == "text" and c.name in keys)
    if len(ordered) != len(selected):
        n._refuse()
    return ordered


def _columns(value: object) -> tuple[Column, ...]:
    if not isinstance(value, list) or not value:
        n._refuse()
    if len(value) > MAX_COLUMNS:
        n._refuse("namespace-limit-exceeded")
    columns = []
    seen = set()
    for item in value:
        if not isinstance(item, dict) or set(item) != {"name", "kind", "nullable"}:
            n._refuse()
        c = Column(**item)
        if (
            n._name(c.name) != c.name
            or n._key(c.name) in seen
            or c.kind not in ("text", "integer", "boolean")
            or type(c.nullable) is not bool
        ):
            n._refuse()
        seen.add(n._key(c.name))
        columns.append(c)
    return tuple(columns)


def create_request(
    info: n.NamespaceInfo,
    operation_id: str,
    entry_id: str,
    parent_id: str,
    name: str,
    columns: tuple[Column, ...],
    searchable: tuple[str, ...] = (),
    metadata: dict[str, Any] | None = None,
) -> n.MutationRequest:
    """Build an ordinary replayable namespace mutation. Save it before dispatch."""
    if (
        not isinstance(columns, tuple)
        or not all(type(c) is Column for c in columns)
        or not isinstance(searchable, tuple)
    ):
        n._refuse()
    args = {
        "entry_id": entry_id,
        "parent_id": parent_id,
        "name": name,
        "columns": [asdict(c) for c in columns],
        "searchable": list(searchable),
        "metadata": {} if metadata is None else metadata,
    }
    return n.MutationRequest(
        info.namespace_id, info.cas, info.revision, operation_id, "create-table", args
    )


def _table(handle: NamespaceHandle, table_id: str) -> Table:
    info = handle.load_info()
    touched = handle.touch_entry(n._uuid(table_id), info.revision)
    if touched is None or not touched[1]:
        n._refuse("namespace-entry-missing")
    if touched[0].kind != "table":
        n._refuse("namespace-kind-mismatch")
    row = handle.db.execute("SELECT * FROM live_tables WHERE table_id=?", (table_id,)).fetchone()
    if row is None:
        n._refuse("namespace-storage-recovery-required")
    columns = _columns(n._decode(row[1]))
    searchable = _selection(columns, n._decode(row[2]))
    return Table(
        info.namespace_id,
        table_id,
        columns,
        searchable,
        row[3],
        row[4],
        info.database_generation,
        row[5],
    )


@contextmanager
def _read(handle: NamespaceHandle) -> Iterator[None]:
    with handle.admitted():
        n._authorize(handle.session, "read")
        yield
        n._authorize(handle.session, "read-result")


def get_table(handle: NamespaceHandle, table_id: str) -> Table:
    with _read(handle):
        return _table(handle, table_id)


def _cell(c: Column, value: Cell) -> None:
    if value is None and c.nullable:
        return
    if c.kind == "integer":
        n._integer(value, nonnegative=False)
    elif c.kind == "text":
        n._string(value)
    elif type(value) is not bool:
        n._refuse()


def _cells(columns: tuple[Column, ...], values: dict[str, Cell]) -> str:
    if not isinstance(values, dict) or set(values) != {c.name for c in columns}:
        n._refuse()
    for c in columns:
        _cell(c, values[c.name])
    return n.canonical_bytes(values, limit=MAX_ROW_BYTES).decode()


def row_key(row_id: str) -> str:
    return hashlib.sha256(n._uuid(row_id).encode()).hexdigest()


def _row(db: sqlite3.Connection, record: tuple) -> Row:
    links = tuple(
        Attachment(*r)
        for r in db.execute(
            "SELECT file_id,cas_id FROM row_links WHERE table_id=? AND row_id=? ORDER BY file_id",
            record[:2],
        )
    )
    return Row(*record[:6], n._decode(record[6]), links)


def _current(db: sqlite3.Connection, table_id: str, row_id: str, version: int | None) -> Row:
    record = db.execute(
        "SELECT * FROM live_rows WHERE table_id=? AND row_id=? AND cells IS NOT NULL",
        (table_id, n._uuid(row_id)),
    ).fetchone()
    if record is None:
        n._refuse("namespace-row-missing")
    if version is not None and n._integer(version) != record[2]:
        n._refuse("namespace-row-conflict")
    return _row(db, record)


def get_row(
    handle: NamespaceHandle, table_id: str, row_id: str, *, if_version: int | None = None
) -> Row:
    with _read(handle):
        _table(handle, table_id)
        return _current(handle.db, table_id, row_id, if_version)


def _limit(limit: int) -> int:
    if not 1 <= n._integer(limit) <= n.MAX_PAGE:
        n._refuse("namespace-limit-exceeded")
    return limit


def _page_charge(record: tuple, row: Row | None) -> int:
    # Limit the page's payload as well as its row count. Include file references.
    return 256 + (len(record[6].encode()) + 160 * len(row.attachments) if row else 0)


def select(
    handle: NamespaceHandle,
    table_id: str,
    *,
    where: Eq | None = None,
    after: RowCursor | None = None,
    limit: int = 50,
) -> RowPage:
    """Use a snapshot-bound keyset cursor. Equality is strict and never accepts SQL."""
    with _read(handle):
        table = _table(handle, table_id)
        _limit(limit)
        if where is not None:
            if type(where) is not Eq:
                n._refuse()
            column = next((c for c in table.columns if c.name == where.column), None)
            if column is None:
                n._refuse()
            _cell(column, where.value)
        predicate = hashlib.sha256(n.canonical_bytes(n._plain(where))).hexdigest()
        start = 0
        if after is not None:
            if type(after) is not RowCursor:
                n._refuse()
            start = n._integer(after.inserted)

        def cursor(inserted: int) -> RowCursor:
            return RowCursor(
                table_id,
                table.generation,
                table.schema_revision,
                table.sequence,
                predicate,
                inserted,
            )

        if after is not None and after != cursor(start):
            n._refuse("namespace-cursor-expired")
        rows = []
        remaining = n.MAX_MANIFEST_BYTES
        for record in handle.db.execute(
            "SELECT * FROM live_rows WHERE table_id=? AND inserted>? "
            "AND cells IS NOT NULL ORDER BY inserted",
            (table_id, start),
        ):
            if where is not None and n._decode(record[6])[where.column] != where.value:
                continue
            row = _row(handle.db, record)
            remaining -= _page_charge(record, row)
            if len(rows) == limit or remaining < 0:
                return RowPage(table, tuple(rows), cursor(rows[-1].inserted))
            rows.append(row)
        return RowPage(table, tuple(rows), None)


def changes(
    handle: NamespaceHandle,
    table_id: str,
    *,
    after: int = 0,
    generation: str | None = None,
    limit: int = 50,
) -> ChangePage:
    """Current state by most recent change. Advance only after settling the returned page."""
    with _read(handle):
        table = _table(handle, table_id)
        if (generation is not None and generation != table.generation) or (
            n._integer(after) > table.sequence
        ):
            n._refuse("namespace-cursor-expired")
        items = []
        remaining = n.MAX_MANIFEST_BYTES
        for record in handle.db.execute(
            "SELECT * FROM live_rows WHERE table_id=? AND sequence>? ORDER BY sequence LIMIT ?",
            (table_id, after, _limit(limit) + 1),
        ):
            row = _row(handle.db, record) if record[6] is not None else None
            remaining -= _page_charge(record, row)
            if len(items) == limit or remaining < 0:
                return ChangePage(table, tuple(items), items[-1].sequence)
            items.append(
                RowChange(
                    record[1] if row is None else row_key(row.row_id), record[4], record[5], row
                )
            )
        return ChangePage(table, tuple(items), table.sequence)


def _receipt(handle: NamespaceHandle, op: str, digest: str | None = None) -> RowReceipt | None:
    if not _enabled(handle.db):
        return None
    record = handle.db.execute("SELECT * FROM row_receipts WHERE operation_id=?", (op,)).fetchone()
    if record is None:
        return None
    if digest is not None and record[1] != digest:
        n._refuse("namespace-operation-conflict")
    return RowReceipt(handle.anchor.namespace_id, op, *record[2:], redacted=record[2] is None)


def row_operation(handle: NamespaceHandle, operation_id: str) -> RowReceipt | None:
    with _read(handle):
        return _receipt(handle, n._uuid(operation_id))


def released_files(handle: NamespaceHandle, operation_id: str) -> tuple[str, ...]:
    """Unshared files released by this erasure, recoverable until explicitly excised."""
    with _read(handle):
        n._uuid(operation_id)
        if not _enabled(handle.db):
            return ()
        return tuple(
            r[0]
            for r in handle.db.execute(
                "SELECT file_id FROM row_releases WHERE operation_id=? ORDER BY file_id",
                (operation_id,),
            )
        )


def linked_files(handle: NamespaceHandle, table_ids: tuple[str, ...]) -> tuple[str, ...]:
    """Files whose last linked table is in the supplied set, including retained tables."""
    with _read(handle):
        selected = {n._uuid(value) for value in table_ids}
        if not _enabled(handle.db):
            return ()
        owned = set()
        for table_id in selected:
            owned.update(
                row[0]
                for row in handle.db.execute(
                    "SELECT file_id FROM row_links WHERE table_id=?", (table_id,)
                )
            )
        return tuple(
            sorted(
                file_id
                for file_id in owned
                if all(
                    r[0] in selected
                    for r in handle.db.execute(
                        "SELECT table_id FROM row_links WHERE file_id=?", (file_id,)
                    )
                )
            )
        )


def _validate_request(request: RowWrite) -> tuple[RowWrite, str]:
    if (
        type(request) is not RowWrite
        or request.kind not in ("insert", "update", "erase", "select-columns")
        or not isinstance(request.values, dict)
        or not isinstance(request.attachments, tuple)
        or not all(type(a) is Attachment for a in request.attachments)
    ):
        n._refuse()
    n._uuid(request.operation_id)
    n._uuid(request.table_id)
    n._integer(request.schema_revision)
    if request.kind in ("update", "erase"):
        n._uuid(request.row_id)
        n._integer(request.if_version)
    elif request.row_id is not None or request.if_version is not None:
        n._refuse()
    if request.kind == "select-columns":
        if not isinstance(request.searchable, tuple):
            n._refuse()
    elif request.searchable is not None:
        n._refuse()
    if request.kind in ("erase", "select-columns") and (request.values or request.attachments):
        n._refuse()
    if request.kind == "update" and not (request.values or request.attachments):
        n._refuse()
    if len(request.attachments) > n.MAX_PAGE:
        n._refuse("namespace-limit-exceeded")
    seen = set()
    links = []
    for a in request.attachments:
        if (
            n._uuid(a.entry_id) in seen
            or not isinstance(a.cas_id, str)
            or n._CAS.fullmatch(a.cas_id) is None
        ):
            n._refuse()
        seen.add(a.entry_id)
        links.append(asdict(a))
    value = {
        **vars(request),
        "attachments": links,
        "searchable": list(request.searchable) if request.searchable is not None else None,
    }
    raw = n.canonical_bytes(value)
    # Detach from mutable caller dictionaries before using the fingerprint.
    frozen = n._decode(raw)
    frozen["attachments"] = tuple(Attachment(**a) for a in frozen["attachments"])
    if frozen["searchable"] is not None:
        frozen["searchable"] = tuple(frozen["searchable"])
    return RowWrite(**frozen), hashlib.sha256(raw).hexdigest()


def _check_file(handle: NamespaceHandle, attachment: Attachment) -> None:
    file = handle.touch_entry(attachment.entry_id, handle.load_info().revision)
    if file is None or not file[1]:
        n._refuse("namespace-entry-missing")
    if file[0].kind != "file":
        n._refuse("namespace-kind-mismatch")
    if file[0].cas_id != attachment.cas_id:
        n._refuse("namespace-content-mismatch")
    if handle.db.execute(
        "SELECT 1 FROM row_releases WHERE file_id=?", (attachment.entry_id,)
    ).fetchone():
        n._refuse("namespace-dependency-conflict")


def _erase(db: sqlite3.Connection, row: Row, seq: int, stamp: int, op: str) -> None:
    keys = (row.table_id, row.row_id)
    db.execute("DELETE FROM row_links WHERE table_id=? AND row_id=?", keys)
    db.execute(
        "UPDATE live_rows SET row_id=?,cells=NULL,sequence=?,changed_ms=?,version=0 "
        "WHERE table_id=? AND row_id=?",
        (row_key(row.row_id), seq, stamp, *keys),
    )
    db.execute(
        "UPDATE row_receipts SET table_id=NULL,row_id=NULL,version=NULL,sequence=NULL,"
        "schema_revision=NULL,kind=NULL WHERE table_id=? AND row_id=?",
        keys,
    )
    for a in row.attachments:
        db.execute(
            "INSERT INTO row_releases SELECT ?,? WHERE NOT EXISTS "
            "(SELECT 1 FROM row_links WHERE file_id=?)",
            (op, a.entry_id, a.entry_id),
        )


def _apply(handle: NamespaceHandle, table: Table, request: RowWrite, digest: str) -> RowReceipt:
    db = handle.db
    if table.schema_revision != request.schema_revision:
        n._refuse("namespace-schema-conflict")
    if table.sequence >= n.MAX_INTEGER:
        n._refuse("namespace-revision-exhausted")
    seq, stamp = table.sequence + 1, _now()
    tid = table.table_id
    op = request.operation_id
    schema = table.schema_revision
    row_id = request.row_id
    version = None
    row = None
    searchable = table.searchable
    if request.kind == "select-columns":
        searchable = _selection(table.columns, list(request.searchable))
        if schema >= n.MAX_INTEGER:
            n._refuse("namespace-revision-exhausted")
        schema += 1
    else:
        if request.kind == "insert":
            row_id = str(uuid.uuid4())
            if db.execute(
                "SELECT 1 FROM live_rows WHERE table_id=? AND row_id IN (?,?)",
                (tid, row_id, row_key(row_id)),
            ).fetchone():
                n._refuse("namespace-operation-conflict")
            version = 1
        else:
            row = _current(db, tid, row_id, request.if_version)
            version = row.version + 1
        if request.kind != "erase":
            values = ({} if row is None else row.values) | request.values
            cells = _cells(table.columns, values)
            if row and len(row.attachments) + len(request.attachments) > n.MAX_PAGE:
                n._refuse("namespace-limit-exceeded")
            existing = {a.entry_id for a in row.attachments} if row else set()
            for a in request.attachments:
                if a.entry_id in existing:
                    n._refuse("namespace-dependency-conflict")
                _check_file(handle, a)
            if row is None:
                db.execute(
                    "INSERT INTO live_rows VALUES (?,?,?,?,?,?,?)",
                    (tid, row_id, version, seq, seq, stamp, cells),
                )
            else:
                db.execute(
                    "UPDATE live_rows SET version=?,sequence=?,changed_ms=?,cells=? "
                    "WHERE table_id=? AND row_id=?",
                    (version, seq, stamp, cells, tid, row_id),
                )
            db.executemany(
                "INSERT INTO row_links VALUES (?,?,?,?)",
                [(tid, row_id, a.entry_id, a.cas_id) for a in request.attachments],
            )
    db.execute(
        "UPDATE live_tables SET sequence=?,schema_revision=?,searchable=?,"
        "changed_ms=? WHERE table_id=?",
        (seq, schema, n.canonical_bytes(list(searchable)).decode(), stamp, tid),
    )
    result = RowReceipt(table.namespace_id, op, tid, row_id, version, seq, schema, request.kind)
    db.execute(
        "INSERT INTO row_receipts VALUES (?,?,?,?,?,?,?,?)",
        (op, digest, tid, row_id, version, seq, schema, request.kind),
    )
    if request.kind == "erase":
        _erase(db, row, seq, stamp, op)
    return result


def write(handle: NamespaceHandle, request: RowWrite) -> RowReceipt:
    """Apply once or return the original compact result. Never journal row values."""
    from castle import namespace_store as store

    with handle.admitted():
        if handle.read_only:
            n._refuse("namespace-access-denied")
        request, digest = _validate_request(request)
        kind = "table-" + request.kind
        n._authorize(handle.session, kind)
        op = request.operation_id
        previous = _receipt(handle, op, digest)
        if previous is not None:
            n._authorize(handle.session, "acknowledge")
            return previous
        if handle._reservation(op) is not None:
            n._refuse("namespace-operation-conflict")
        table = _table(handle, request.table_id)
        handle.db.execute("BEGIN IMMEDIATE")
        handle.operation_id = op
        handle.write_started = True
        try:
            result = _apply(handle, table, request, digest)
            n._authorize(handle.session, kind)
        except n.NamespaceError:
            handle.db.execute("ROLLBACK")
            handle.write_started = False
            raise
        handle.effect = "recovery-required"
        store._commit(handle.db)
        handle.effect = "namespace-committed"
        n._authorize(handle.session, "acknowledge")
        return result


def _check_links(db: sqlite3.Connection, affected: set[str]) -> None:
    if _enabled(db):
        for key in affected:
            if any(
                item[0] not in affected
                for item in db.execute("SELECT table_id FROM row_links WHERE file_id=?", (key,))
            ):
                n._refuse("namespace-dependency-conflict")


def _commit_entries(db: sqlite3.Connection, request: dict[str, Any]) -> None:
    args = request["args"]
    if request["kind"] == "create-table":
        db.execute(
            "INSERT INTO live_tables VALUES (?,?,?,1,0,?)",
            (
                args["entry_id"],
                n.canonical_bytes(args["columns"]).decode(),
                n.canonical_bytes(args["searchable"]).decode(),
                _now(),
            ),
        )
    elif request["kind"] == "duplicate" and _enabled(db):
        mapping = {pair["source_id"]: pair["new_id"] for pair in args["identities"]}
        for old, new in mapping.items():
            inserted = db.execute(
                "INSERT INTO live_tables SELECT ?,columns_json,searchable,schema_revision,"
                "sequence,changed_ms FROM live_tables WHERE table_id=?",
                (new, old),
            )
            if not inserted.rowcount:
                continue
            db.execute(
                "INSERT INTO live_rows SELECT ?,row_id,version,inserted,sequence,changed_ms,"
                "cells FROM live_rows WHERE table_id=? AND cells IS NOT NULL",
                (new, old),
            )
            for rid, file_id, cas_id in db.execute(
                "SELECT row_id,file_id,cas_id FROM row_links WHERE table_id=?", (old,)
            ):
                db.execute(
                    "INSERT INTO row_links VALUES (?,?,?,?)",
                    (new, rid, mapping.get(file_id, file_id), cas_id),
                )


def _retained(db: sqlite3.Connection, removed: set[str]) -> dict[str, list[tuple]]:
    """Preserve independent copies, redact replay outcomes and release removed files."""
    if not _enabled(db):
        return {}
    _check_links(db, removed)
    result = {}
    for table in _TABLES:
        records = []
        for row in db.execute(f"SELECT * FROM {table} ORDER BY 1"):
            if table == "row_receipts":
                if row[2] in removed:
                    row = (*row[:2], None, None, None, None, None, None)
            elif table == "row_releases":
                if row[1] in removed:
                    continue
            elif row[0] in removed:
                continue
            records.append(row)
        result[table] = sorted(records)
    return result


def _validate(handle: NamespaceHandle) -> None:
    """Whole-image checks only. A foreground row mutation touches no unrelated rows."""
    db = handle.db
    expected = {tid for (tid,) in db.execute("SELECT entry_id FROM entries WHERE kind='table'")}
    if not _enabled(db):
        if expected:
            n._refuse("namespace-storage-recovery-required")
        return
    if expected != {tid for (tid,) in db.execute("SELECT table_id FROM live_tables")}:
        n._refuse("namespace-storage-recovery-required")
    for tid, raw, search, schema, seq, stamp in db.execute("SELECT * FROM live_tables"):
        columns = _columns(n._decode(raw))
        if list(_selection(columns, n._decode(search))) != n._decode(search):
            n._refuse("namespace-storage-recovery-required")
        if not 1 <= n._integer(schema) <= n._integer(seq) + 1 or not n._integer(stamp):
            n._refuse("namespace-storage-recovery-required")
        for rid, version, inserted, changed, ms, cells in db.execute(
            "SELECT row_id,version,inserted,sequence,changed_ms,cells FROM live_rows "
            "WHERE table_id=?",
            (tid,),
        ):
            if not (1 <= n._integer(inserted) <= n._integer(changed) <= seq and n._integer(ms)):
                n._refuse("namespace-storage-recovery-required")
            if cells is None:
                if version != 0 or not n._CAS.fullmatch("sha256:" + rid):
                    n._refuse("namespace-storage-recovery-required")
            elif (
                not n._uuid(rid)
                or not 1 <= n._integer(version) <= changed
                or _cells(columns, n._decode(cells)) != cells
            ):
                n._refuse("namespace-storage-recovery-required")
    if db.execute(
        "SELECT 1 FROM row_links l JOIN entries e ON e.entry_id=l.file_id "
        "JOIN entries t ON t.entry_id=l.table_id JOIN live_rows r USING(table_id,row_id) "
        "WHERE e.kind!='file' OR e.cas_id IS NOT l.cas_id OR r.cells IS NULL "
        "OR (t.live=1 AND e.live=0) LIMIT 1"
    ).fetchone():
        n._refuse("namespace-storage-recovery-required")
    if db.execute(
        "SELECT 1 FROM row_releases a JOIN row_receipts b USING(operation_id) "
        "JOIN entries e ON e.entry_id=a.file_id WHERE b.table_id IS NOT NULL "
        "OR e.kind!='file' OR EXISTS (SELECT 1 FROM row_links l WHERE l.file_id=a.file_id) "
        "LIMIT 1"
    ).fetchone():
        n._refuse("namespace-storage-recovery-required")
    reserved = handle.authority_ids()
    for table, key in (
        ("entry_reservations", "entry_id"),
        ("snapshot_reservations", "snapshot_id"),
        ("operations", "operation_id"),
    ):
        if db.execute(
            f"SELECT 1 FROM row_receipts r JOIN {table} t ON t.{key}=r.operation_id LIMIT 1"
        ).fetchone():
            n._refuse("namespace-storage-recovery-required")
    for op, digest, tid, rid, version, seq, schema, kind in db.execute(
        "SELECT * FROM row_receipts"
    ):
        if n._uuid(op) in reserved or not n._CAS.fullmatch("sha256:" + digest):
            n._refuse("namespace-storage-recovery-required")
        if tid is None:
            if any(item is not None for item in (rid, version, seq, schema, kind)):
                n._refuse("namespace-storage-recovery-required")
            continue
        if kind == "select-columns":
            if rid is not None or version is not None:
                n._refuse("namespace-storage-recovery-required")
        elif (
            kind not in ("insert", "update")
            or not db.execute(
                "SELECT 1 FROM live_rows WHERE table_id=? AND row_id=? AND version>=? "
                "AND sequence>=? AND cells IS NOT NULL",
                (tid, n._uuid(rid), n._integer(version), seq),
            ).fetchone()
        ):
            n._refuse("namespace-storage-recovery-required")
        if not db.execute(
            "SELECT 1 FROM live_tables WHERE table_id=? AND schema_revision>=? AND sequence>=?",
            (tid, n._integer(schema), n._integer(seq)),
        ).fetchone():
            n._refuse("namespace-storage-recovery-required")
