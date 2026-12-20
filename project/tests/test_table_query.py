"""Relational isolation, complete bounded reads and real source-work measurements."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Event, get_ident

import pytest

from castle import namespace as n
from castle import namespace_excision as cut
from castle import table_query as q
from castle import tables as t
from castle.namespace_environment import LocalSession

from .test_namespace import Case, _id
from .test_tables import _create, _edit, _erase, _insert


def test_logical_relations_values_and_metadata(tmp_path):
    case = Case(tmp_path / "values")
    with case.open() as h:
        request = t.create_request(
            h.info(),
            _id(),
            _id(),
            h.info().root_id,
            "quoted",
            (t.Column("__ROW_ID"), t.Column('say "hi"'), t.Column("amount", "integer")),
        )
        tid = n.execute_namespace(h, request, {}).affected_entry_ids[0]
        row = t.write(
            h,
            t.RowWrite(
                tid,
                1,
                _id(),
                "insert",
                values={
                    "__ROW_ID": "user column",
                    'say "hi"': "exact\0text",
                    "amount": n.MAX_INTEGER,
                },
            ),
        )
        assert t.query(h, "SELECT * FROM a", tables={"a": tid}) == t.QueryResult(
            ("__ROW_ID", 'say "hi"', "amount", "___row_id", "__version", "__inserted"),
            (("user column", "exact\0text", n.MAX_INTEGER, row.row_id, 1, 1),),
        )
        assert t.query(
            h, "SELECT amount AS x, amount AS x FROM a WHERE amount < ?", (0,), tables={"a": tid}
        ) == t.QueryResult(("x", "x"), ())
        other = _create(h)
        t.write(h, _insert(other, "match"))
        result = t.query(
            h,
            "SELECT a.___row_id, b.body, avg(a.amount), count(*) "
            "FROM a JOIN b ON a.__inserted=b.__inserted "
            "WHERE b.__inserted=(SELECT min(__inserted) FROM b)",
            tables={"a": tid, "b": other},
        )
        assert result.rows == ((row.row_id, "match", float(n.MAX_INTEGER), 1),)
        assert t.query(h, "SELECT ?", (2**60 + 3,), tables={"a": tid}).rows == ((2**60 + 3,),)
        assert t.query(h, "SELECT priority, read FROM b", tables={"b": other}).rows == ((None, 0),)


def test_query_refusals_are_safe_complete_and_leave_writer_usable(tmp_path, monkeypatch):
    case = Case(tmp_path / "refusals")
    with case.open() as h:
        tid = _create(h)
        t.write(h, _insert(tid, "one"))
        t.write(h, _insert(tid, "two"))
        invalid = [
            ("SELECT missing_private_sentinel FROM a", ()),
            ("SELECT \ud800", ()),
            ("SELECT ?", (2**80,)),
            ("SELECT ?", (True,)),
            ("SELECT ?", (float("inf"),)),
            ("SELECT ?", ()),
            ("SELECT * FROM a; SELECT 1", ()),
            ("SELECT * FROM main.live_rows", ()),
            ("SELECT * FROM sqlite_master", ()),
            ("SELECT sqlite_version()", ()),
            ("DELETE FROM a", ()),
            ("PRAGMA journal_mode", ()),
            ("ATTACH ':memory:' AS other", ()),
            ("EXPLAIN SELECT * FROM a", ()),
        ]
        for statement, parameters in invalid:
            with pytest.raises(n.NamespaceError) as caught:
                t.query(h, statement, parameters, tables={"a": tid})
            assert caught.value.code == "namespace-request-invalid"
            assert caught.value.__cause__ is None and caught.value.__context__ is None
            assert not h.failed
        with pytest.raises(n.NamespaceError, match="namespace-request-invalid"):
            t.query(h, "SELECT 1", tables=None)
        with pytest.raises(n.NamespaceError, match="namespace-limit-exceeded"):
            t.query(h, "SELECT 1", tables={f"a{i}": tid for i in range(t.MAX_QUERY_TABLES + 1)})
        for setting, value in (
            ("_VISITS", 1),
            ("_STEPS", 20),
            ("_RESULT_BYTES", 50),
            ("_SECONDS", 0),
        ):
            with monkeypatch.context() as patch:
                patch.setattr(q, setting, value)
                with pytest.raises(n.NamespaceError, match="namespace-limit-exceeded") as kept:
                    t.query(h, "SELECT * FROM a", tables={"a": tid})
            assert t.write(h, _insert(tid, "after budget")).version == 1
            assert kept.value.code == "namespace-limit-exceeded"
        with pytest.raises(n.NamespaceError, match="namespace-limit-exceeded") as retained:
            t.query(h, "SELECT body FROM a", tables={"a": tid}, max_rows=1)
        assert t.write(h, _insert(tid, "after invalid SQL")).version == 1
        assert retained.value.code == "namespace-limit-exceeded"
        connect = sqlite3.connect

        class ScanFailure(sqlite3.Connection):
            def execute(self, sql, parameters=()):
                if sql == fault_statement:
                    if fault_code is None:
                        return super().execute("SELECT 1")
                    error = sqlite3.OperationalError("private I/O details")
                    error.sqlite_errorcode = fault_code
                    raise error
                return super().execute(sql, parameters)

        def failing_connection(*args, **kwargs):
            return connect(*args, **kwargs, factory=ScanFailure)

        for fault_statement, fault_code, category in (
            ("SELECT body FROM a", sqlite3.SQLITE_IOERR, "namespace-io-failed"),
            (
                "SELECT sqlite_compileoption_used('TEMP_STORE=0')",
                None,
                "namespace-protection-unsupported",
            ),
            (
                "SELECT sqlite_compileoption_used('TEMP_STORE=0')",
                sqlite3.SQLITE_ERROR,
                "namespace-protection-unsupported",
            ),
            ("SELECT 1 FROM main.namespace", sqlite3.SQLITE_ERROR, "namespace-io-failed"),
        ):
            with monkeypatch.context() as patch:
                patch.setattr(q.sqlite3, "connect", failing_connection)
                with pytest.raises(n.NamespaceError, match=category) as failure:
                    t.query(h, "SELECT body FROM a", tables={"a": tid})
                assert failure.value.__context__ is None
        assert t.write(h, _insert(tid, "after I/O refusal")).version == 1


def test_source_visits_for_positions_timestamp_scans_and_joins(
    tmp_path, monkeypatch, record_property
):
    # One public-write seed per size; no fsync weakening or alternative row authority.
    case = Case(tmp_path / "work")
    observed = []
    original = q._Budget

    class Measured(original):
        def __init__(self):
            super().__init__()
            observed.append(self)

    monkeypatch.setattr(q, "_Budget", Measured)
    measurements = []
    with case.open() as h:
        for size in (512, 4096):
            tid = _create(h, f"size{size}")
            first = None
            for index in range(size):
                row = t.write(
                    h,
                    replace(
                        _insert(tid, str(index)),
                        values={
                            "body": str(index),
                            "priority": (index * 137) % (size // 2),
                            "read": False,
                        },
                    ),
                )
                if first is None:
                    first = row
            t.write(h, _edit(first, "edited first"))
            middle = size // 2
            for name, sql, params, expected in (
                (
                    "latest",
                    "ORDER BY __inserted DESC LIMIT ?",
                    (50,),
                    tuple(range(size, size - 50, -1)),
                ),
                (
                    "before",
                    "WHERE __inserted < ? ORDER BY __inserted DESC LIMIT ?",
                    (middle, 50),
                    tuple(range(middle - 1, middle - 51, -1)),
                ),
                (
                    "after",
                    "WHERE __inserted > ? ORDER BY __inserted LIMIT ?",
                    (middle, 50),
                    tuple(range(middle + 1, middle + 51)),
                ),
            ):
                result = t.query(h, "SELECT __inserted FROM a " + sql, params, tables={"a": tid})
                assert tuple(r[0] for r in result.rows) == expected
                assert observed[-1].visits == 50, "position read walked unrelated slots"
                measurements.append((size, name, observed[-1].visits, observed[-1].steps))
            result = t.query(
                h,
                "SELECT priority FROM a WHERE priority>=? AND priority<?",
                (17, 42),
                tables={"a": tid},
            )
            assert sorted(r[0] for r in result.rows) == sorted(list(range(17, 42)) * 2)
            assert observed[-1].visits == size, "timestamp scan did not charge source slots"
            measurements.append((size, "timestamp", observed[-1].visits, observed[-1].steps))
            if size == 512:
                with pytest.raises(n.NamespaceError, match="namespace-limit-exceeded"):
                    t.query(
                        h,
                        "SELECT count(*) FROM a JOIN b ON a.body=b.body",
                        tables={"a": tid, "b": tid},
                    )
                assert 0 < observed[-1].visits <= q._VISITS + 1
                measurements.append(
                    (size, "unindexed join refusal", observed[-1].visits, observed[-1].steps)
                )
        # Erased slots still occupy insertion-index keys and must be counted.
        small = _create(h, "tombstones")
        rows = [t.write(h, _insert(small, str(i))) for i in range(32)]
        for row in rows[1:]:
            t.write(h, _erase(row))
        result = t.query(
            h, "SELECT __inserted FROM a ORDER BY __inserted DESC LIMIT 1", tables={"a": small}
        )
        assert result.rows == ((1,),)
        physical = h.db.execute(
            "SELECT count(*) FROM live_rows WHERE table_id=?", (small,)
        ).fetchone()[0]
        assert observed[-1].visits == physical == 32, "erased source slots escaped accounting"
    record_property("source_work", json.dumps(measurements))


def test_committed_snapshot_serializes_edits_and_rechecks_result_authority(tmp_path, monkeypatch):
    case = Case(tmp_path / "snapshot")
    entered, release, attempted = Event(), Event(), Event()
    writer_id = []
    with case.open() as h:
        tid, other = _create(h), _create(h, "other")
        row = t.write(h, _insert(tid, "before"))
        t.write(h, _insert(other, "member"))
        retirement = case.request(h, "delete-entry", {"entry_id": other})
        original_visit, mutex = q._Budget.visit, h.mutex

        class ObservedMutex:
            def __enter__(self):
                if writer_id and get_ident() == writer_id[0]:
                    attempted.set()
                return mutex.__enter__()

            def __exit__(self, *args):
                return mutex.__exit__(*args)

        def visit(self, identity):
            entered.set()
            assert release.wait(10), "reader not released"
            return original_visit(self, identity)

        def mutate(action):
            writer_id.append(get_ident())
            return action()

        with monkeypatch.context() as patch:
            patch.setattr(h, "mutex", ObservedMutex())
            patch.setattr(q._Budget, "visit", visit)
            # Synchronization time is outside the production execution-time proof.
            patch.setattr(q, "_SECONDS", 30)
            for action, expected in (
                (lambda: t.write(h, _edit(row, "after")), ("before", 1, 1, 1)),
                (lambda: t.write(h, _insert(tid, "inserted")), ("after", 2, 1, 1)),
                (lambda: n.execute_namespace(h, retirement, {}), ("after", 2, 1, 2)),
            ):
                entered.clear()
                release.clear()
                attempted.clear()
                writer_id.clear()
                with ThreadPoolExecutor(max_workers=2) as pool:
                    reader = pool.submit(
                        t.query,
                        h,
                        "SELECT a.body,a.__version,a.__inserted,"
                        "(SELECT count(*) FROM a) FROM a JOIN b ON a.__inserted=b.__inserted",
                        tables={"a": tid, "b": other},
                    )
                    try:
                        assert entered.wait(10)
                        writer = pool.submit(mutate, action)
                        assert attempted.wait(10)
                        assert not writer.done(), "mutation overlapped admitted snapshot"
                    finally:
                        release.set()
                    assert reader.result(timeout=10).rows == (expected,)
                    writer.result(timeout=10)
        assert t.query(
            h, "SELECT body,__version,__inserted FROM a ORDER BY __inserted", tables={"a": tid}
        ).rows == (
            ("after", 2, 1),
            ("inserted", 1, 3),
        )
        with pytest.raises(n.NamespaceError, match="namespace-entry-missing"):
            t.query(h, "SELECT * FROM b", tables={"b": other})
        authorize = case.session.check_authorized

        def revoke(kind):
            if kind == "read-result":
                n._refuse("namespace-access-denied")
            authorize(kind)

        with monkeypatch.context() as patch:
            patch.setattr(case.session, "check_authorized", revoke)
            with pytest.raises(n.NamespaceError, match="namespace-access-denied"):
                t.query(h, "SELECT body FROM a", tables={"a": tid})
        assert t.write(h, _insert(tid, "after revoked result")).version == 1


def test_reopen_readonly_retirement_replacement_and_damaged_cells(tmp_path):
    case = Case(tmp_path / "lifecycle")
    successor = case.directory / "next"
    with case.open() as h:
        tid, doomed = _create(h), _create(h, "doomed")
        saved = t.write(h, _insert(tid, "retained"))
        removed = t.write(h, _insert(doomed, "erase"))
        t.write(h, _erase(removed))
        assert t.query(h, "SELECT * FROM a", tables={"a": doomed}).rows == ()
        assert t.query(h, "SELECT body FROM a WHERE body>?", ("",), tables={"a": doomed}).rows == ()
        assert (
            t.query(
                h, "SELECT a.body FROM a JOIN b ON a.body=b.body", tables={"a": doomed, "b": tid}
            ).rows
            == ()
        )
        proposal = cut.propose_cleanup(h, _id(), entry_ids=(doomed,), exclusive=True)
        cut.execute_cleanup(
            h,
            proposal.request,
            {"predecessor_root": case.cas_root, "successor_root": successor},
            exclusive=True,
        )
    session = LocalSession(case.root, successor, case.directory / "domain.lock")
    with n.open_namespace(case.root, successor, session) as h:
        assert t.query(h, "SELECT body FROM a", tables={"a": tid}).rows == (("retained",),)
        with pytest.raises(n.NamespaceError, match="namespace-entry-missing"):
            t.query(h, "SELECT 1", tables={"unused": doomed})

    def image():
        return {
            str(p.relative_to(case.directory)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in case.directory.rglob("*")
            if p.is_file()
        }

    before = image()
    session = LocalSession(case.root, successor, case.directory / "domain.lock", read_only=True)
    with n.open_namespace_readonly(case.root, successor, session) as h:
        assert t.query(h, "SELECT __row_id FROM a", tables={"a": tid}).rows == ((saved.row_id,),)
    assert image() == before, "read-only query changed managed files"
    session = LocalSession(case.root, successor, case.directory / "domain.lock")
    with n.open_namespace(case.root, successor, session) as h:
        h.db.execute("UPDATE live_rows SET cells='broken' WHERE table_id=?", (tid,))
        for read in (
            lambda: t.get_row(h, tid, saved.row_id),
            lambda: t.query(h, "SELECT body FROM a", tables={"a": tid}),
        ):
            with pytest.raises(n.NamespaceError, match="namespace-format-unsupported"):
                read()
        h.db.execute(
            "UPDATE live_rows SET cells=? WHERE table_id=?",
            (
                n.canonical_bytes({"body": [], "priority": None, "read": False}).decode(),
                tid,
            ),
        )
        with pytest.raises(n.NamespaceError, match="namespace-format-unsupported"):
            t.query(h, "SELECT body FROM a", tables={"a": tid})
