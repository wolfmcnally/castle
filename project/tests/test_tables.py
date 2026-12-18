"""Public row behavior and destructive boundaries against synthetic, disposable stores."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier

import pytest

from castle import cas
from castle import namespace as n
from castle import namespace_excision as cut
from castle import namespace_store as store
from castle import tables as t
from castle.namespace_environment import DirectoryDestination, LocalSession

from .test_namespace import Case, _id


def _create(h, name="chat", parent=None):
    info = h.info()
    req = t.create_request(
        info,
        _id(),
        _id(),
        parent or info.root_id,
        name,
        (t.Column("body"), t.Column("priority", "integer", True), t.Column("read", "boolean")),
        ("body",),
    )
    result = n.execute_namespace(h, req, {})
    assert (
        n.namespace_operation_target(h, req.operation_id).primary_entry_id == req.args["entry_id"]
    )
    return result.affected_entry_ids[0]


def _insert(tid, body, links=()):
    return t.RowWrite(
        tid,
        1,
        _id(),
        "insert",
        values={"body": body, "priority": None, "read": False},
        attachments=links,
    )


def _edit(added, text):
    return t.RowWrite(
        added.table_id,
        added.schema_revision,
        _id(),
        "update",
        added.row_id,
        added.version,
        {"body": text},
    )


def _erase(added):
    return t.RowWrite(
        added.table_id, added.schema_revision, _id(), "erase", added.row_id, added.version
    )


def _absent(root, *tokens):
    for f in root.rglob("*"):
        if f.is_file():
            data = f.read_bytes()
            for token in tokens:
                assert token.encode() not in data, (token, f.name)


def test_rows_retry_selection_and_recovery(tmp_path):
    case = Case(tmp_path / "rows")
    with case.open() as h:
        tid = _create(h)
        with pytest.raises(n.NamespaceError, match="namespace-name-conflict"):
            _create(h, "CHAT")
        first = _insert(tid, "discard-me-SM8XW")
        a = t.write(h, first)
        b = t.write(h, _insert(tid, "keep-me"))
        assert b.row_id != a.row_id and h.info().revision == 1
        page = t.select(h, tid, where=t.Eq("priority", None), limit=1)
        assert [r.row_id for r in page.rows] == [a.row_id]
        assert (
            t.select(h, tid, where=t.Eq("priority", None), after=page.after).rows[0].row_id
            == b.row_id
        )
        with pytest.raises(n.NamespaceError, match="namespace-cursor-expired"):
            t.select(h, tid, where=t.Eq("read", False), after=page.after)
        with pytest.raises(n.NamespaceError, match="namespace-request-invalid"):
            t.write(h, replace(_edit(a, "wrong"), values={"priority": False}))
        edited = _edit(a, "new-TA58P")
        c = t.write(h, edited)
        with pytest.raises(n.NamespaceError, match="namespace-cursor-expired"):
            t.select(h, tid, where=t.Eq("priority", None), after=page.after)
        assert t.write(h, first) == a
        with pytest.raises(n.NamespaceError, match="namespace-operation-conflict"):
            t.write(h, replace(first, values=first.values | {"body": "conflict"}))
        with pytest.raises(n.NamespaceError, match="namespace-operation-conflict"):
            n.execute_namespace(
                h, replace(case.directory_request(h, "file"), operation_id=a.operation_id), {}
            )
        with pytest.raises(n.NamespaceError, match="namespace-row-conflict"):
            t.get_row(h, tid, a.row_id, if_version=1)
        state = t.write(h, t.RowWrite(tid, 1, _id(), "select-columns", searchable=()))
        assert state.schema_revision == 2 and t.get_table(h, tid).searchable == ()
        assert t.get_row(h, tid, a.row_id).values["body"] == "new-TA58P"
        with pytest.raises(n.NamespaceError, match="namespace-schema-conflict"):
            t.write(h, _edit(c, "stale"))
    _absent(case.root, "discard-me-SM8XW")
    with case.open() as h:
        assert t.write(h, edited) == c
        page = t.changes(h, tid, limit=1)
        assert page.through == b.sequence and page.changes[0].row.row_id == b.row_id
        assert t.changes(h, tid, after=page.through).through == state.sequence
        erase = replace(_erase(c), schema_revision=state.schema_revision)
        gone = t.write(h, erase)
        assert t.changes(h, tid, after=state.sequence).changes == (
            t.RowChange(t.row_key(a.row_id), gone.sequence, t.get_table(h, tid).changed_ms, None),
        )
        for req in (first, edited, erase):
            retry = t.write(h, req)
            assert retry.redacted and retry.row_id is None and retry.table_id is None
        with pytest.raises(n.NamespaceError, match="namespace-operation-conflict"):
            t.write(h, replace(first, values={}))
        with pytest.raises(n.NamespaceError, match="namespace-row-missing"):
            t.get_row(h, tid, a.row_id)
    _absent(case.root, "new-TA58P", a.row_id)
    n.recover_namespace(case.root, case.cas_root, case.session, None)
    before = {f: f.stat().st_mtime_ns for f in case.root.rglob("*")}
    session = LocalSession(case.root, case.cas_root, case.directory / "domain.lock", read_only=True)
    with n.open_namespace_readonly(case.root, case.cas_root, session) as h:
        assert t.get_row(h, tid, b.row_id).values["body"] == "keep-me"
        with pytest.raises(n.NamespaceError, match="namespace-access-denied"):
            t.write(h, first)
    assert {f: f.stat().st_mtime_ns for f in case.root.rglob("*")} == before


def test_concurrent_versions_and_lost_acknowledgment(tmp_path, monkeypatch):
    case = Case(tmp_path / "race")
    with case.open() as h:
        tid = _create(h)
        a, b = (t.write(h, _insert(tid, "equal")) for _ in range(2))
        start = Barrier(3)

        def write(r):
            start.wait()
            try:
                return t.write(h, r)
            except n.NamespaceError as e:
                return e.code

        with ThreadPoolExecutor(max_workers=3) as pool:
            outcomes = list(pool.map(write, [_edit(a, "one"), _edit(a, "two"), _edit(b, "three")]))
        assert outcomes.count("namespace-row-conflict") == 1
        assert outcomes[2].version == 2 and t.get_table(h, tid).sequence == 4
        req = _insert(tid, "recover-this")
        commit = store._commit

        def lost_ack(db):
            commit(db)
            raise sqlite3.OperationalError("synthetic post-commit failure")

        with monkeypatch.context() as patch:
            patch.setattr(store, "_commit", lost_ack)
            with pytest.raises(n.NamespaceError, match="namespace-storage-recovery-required"):
                t.write(h, req)
    n.recover_namespace(case.root, case.cas_root, case.session, None)
    with case.open() as h:
        assert t.row_operation(h, req.operation_id) == t.write(h, req)
        assert [r.row.values["body"] for r in t.changes(h, tid, after=4).changes] == [
            "recover-this"
        ]


def test_only_table_use_crosses_the_released_schema_boundary(tmp_path):
    # Version and exact sorted table/index definitions from the v0.4.0 reader.
    released = "7e3cabd4e32ec655ba1769ea9b7d8db7f9da83cfbc450d2db73e061047e0e63e"

    def readable(db):
        schema = dict(db.execute("SELECT name,sql FROM sqlite_master WHERE sql IS NOT NULL"))
        digest = hashlib.sha256(json.dumps(schema, sort_keys=True).encode()).hexdigest()
        return db.execute("PRAGMA user_version").fetchone() == (2,) and digest == released

    case = Case(tmp_path / "files")
    with case.open() as h:
        n.execute_namespace(h, case.directory_request(h, "folder"), {})
    n.recover_namespace(case.root, case.cas_root, case.session, None)
    with case.open() as h:
        before = readable(h.db)
        _create(h)
        assert (before, readable(h.db)) == (True, False)


def test_row_work_does_not_scan_the_table(tmp_path):
    case = Case(tmp_path / "cost")
    with case.open() as h:
        tid = _create(h)
        added = t.write(h, _insert(tid, "before"))

        def measure(req):
            cost = []
            h.db.set_progress_handler(lambda: cost.append(1), 10)
            try:
                outcome = t.write(h, req)
            finally:
                h.db.set_progress_handler(None, 0)
            return outcome, len(cost)

        edited, small = measure(_edit(added, "after"))
        for _ in range(100):
            t.write(h, _insert(tid, "unrelated"))
        latest, large = measure(_edit(edited, "final"))
        # Allow 120 extra VM instructions for incidental statement variation.
        # A single pass over 100 unrelated rows needs at least 200 instructions.
        assert large <= small + 12
        assert h.db.execute("SELECT count(*) FROM live_rows").fetchone() == (101,)
        assert h.db.execute("SELECT count(*) FROM row_receipts").fetchone() == (103,)
        assert t.get_row(h, tid, latest.row_id).values["body"] == "final"


def _file(case, h, name, data, parent=None, entry=None):
    cid = "sha256:" + hashlib.sha256(data).hexdigest()
    args = {"entry_id": entry or _id(), "content": {"cas_id": cid, "size": len(data)}}
    if not entry:
        args.update(parent_id=parent or h.info().root_id, name=name, metadata={})
    req = case.request(h, "replace-content" if entry else "create-file", args)
    n.execute_namespace(h, req, {cid: data})
    return t.Attachment(args["entry_id"], cid)


def _copy(case, h, source, children=()):
    mapping = {key: _id() for key in (source, *children)}
    case.apply(
        h,
        "duplicate",
        {
            "entry_id": source,
            "name": "duplicate-" + source,
            "parent_id": h.info().root_id,
            "identities": [{"source_id": k, "new_id": v} for k, v in mapping.items()],
        },
    )
    return mapping


def test_link_identity_copy_and_last_release(tmp_path):
    case = Case(tmp_path / "links")
    with case.open() as h:
        folder = n.execute_namespace(h, case.directory_request(h, "folder"), {}).affected_entry_ids[
            0
        ]
        tid = _create(h, parent=folder)
        inside = _file(case, h, "image.bin", b"sample", folder)
        outside = _file(case, h, "text.txt", b"two")
        added = t.write(h, _insert(tid, "snapshot", (inside, outside)))
        with pytest.raises(n.NamespaceError, match="namespace-dependency-conflict"):
            _file(case, h, None, b"changed", entry=inside.entry_id)
        with pytest.raises(n.NamespaceError, match="namespace-dependency-conflict"):
            case.apply(h, "delete-entry", {"entry_id": outside.entry_id})
        copy = _copy(case, h, folder, (tid, inside.entry_id))
        moved = _copy(case, h, tid)[tid]
        case.apply(
            h,
            "relocate",
            {"entry_id": outside.entry_id, "name": "elsewhere", "parent_id": h.info().root_id},
        )
        row = t.get_row(h, copy[tid], added.row_id)
        assert set(row.attachments) == {outside, replace(inside, entry_id=copy[inside.entry_id])}
        with pytest.raises(n.NamespaceError, match="namespace-dependency-conflict"):
            case.apply(h, "delete-subtree", {"entry_id": folder})
        changed = t.write(h, _edit(added, "edited"))
        assert t.get_row(h, moved, row.row_id).values == row.values
        erase = _erase(changed)
        t.write(h, erase)
        assert not t.released_files(h, erase.operation_id)
        assert t.linked_files(h, (moved,)) == (inside.entry_id,)
        release = replace(_erase(added), table_id=moved)
        t.write(h, release)
        assert set(t.linked_files(h, (copy[tid],))) == {copy[inside.entry_id], outside.entry_id}
    with case.open() as h:
        assert t.released_files(h, release.operation_id) == (inside.entry_id,)
        with pytest.raises(n.NamespaceError, match="namespace-dependency-conflict"):
            t.write(h, _insert(tid, "cannot grab a released file", (inside,)))


def test_scoped_cleanup_and_interrupted_replacement(tmp_path, monkeypatch):
    case = Case(tmp_path / "cutover")
    successor = case.directory / "next"
    roots = {"predecessor_root": case.cas_root, "successor_root": successor}
    with case.open() as h:
        tid = _create(h)
        other = _create(h, "survives")
        saved = t.write(h, _insert(other, "untouched"))
        first = _file(case, h, "erase.txt", b"first-secret-7686")
        selected = _file(case, h, None, b"second-secret-61BE", entry=first.entry_id)
        shared = _file(case, h, "one", b"keep-both")
        held = _file(case, h, "two", b"keep-both")
        assert shared.cas_id == held.cas_id
        req = _insert(tid, "erased-table-secret-F8A", (selected, shared))
        t.write(h, req)
        snap = case.apply(h, "snapshot", {"snapshot_id": _id()}).snapshot
        output = case.directory / "external-export"
        info = h.info()
        n.read_namespace(
            h,
            n.ReadRequest(
                info.namespace_id,
                info.cas,
                None,
                "export-snapshot",
                {"snapshot_id": snap.snapshot_id},
            ),
            destination=DirectoryDestination(output, case.root, case.cas_root),
        )
        assert (output / "tree" / "two").read_bytes() == b"keep-both"
        assert not (output / "tree" / "chat").exists()
        assert tid in (output / "snapshot.json").read_text()
        _absent(output, "erased-table-secret-F8A")
        targets = (tid, *t.linked_files(h, (tid,)))
        kwargs = {"entry_ids": targets, "exclusive": True}
        with pytest.raises(n.NamespaceError, match="namespace-dependency-conflict"):
            cut.propose_cleanup(h, _id(), **kwargs)
        actions = (
            {
                "action": "replace",
                "snapshot_id": snap.snapshot_id,
                "remove_entry_ids": list(targets),
                "clear_metadata_entry_ids": [],
            },
        )
        kwargs.update(snapshot_actions=actions)
        proposal = cut.propose_cleanup(h, _id(), **kwargs)
        assert proposal.retained_content_ids == (held.cas_id,)
        mutation = proposal.request
        assert set(mutation.args["selection"]["content_ids"]) == {
            snap.cas_id,
            first.cas_id,
            selected.cas_id,
        }
        assert not successor.exists()
        with monkeypatch.context() as patch:

            def stop(*args, **kwargs):
                raise OSError("interrupted before fresh image")

            patch.setattr(cut, "_fresh_database", stop)
            with pytest.raises(n.NamespaceError, match="namespace-storage-recovery-required"):
                cut.execute_cleanup(h, mutation, roots, exclusive=True)
    recovered = n.recover_namespace(
        case.root,
        case.cas_root,
        case.session,
        dict(
            roots,
            operation_id=mutation.operation_id,
            expected_predecessor=info.cas,
            action="resume",
        ),
    )
    assert recovered.state == "ready"
    session = LocalSession(case.root, successor, case.directory / "domain.lock")
    with n.open_namespace(case.root, successor, session) as h:
        assert t.get_row(h, other, saved.row_id).values["body"] == "untouched"
        assert t.write(h, req).redacted
        assert t.row_operation(h, saved.operation_id) == saved
        with pytest.raises(n.NamespaceError, match="namespace-cursor-expired"):
            t.changes(h, other, generation=info.database_generation)
        with pytest.raises(n.NamespaceError, match="namespace-entry-missing"):
            t.get_table(h, tid)
        assert cas.require_object(successor, held.cas_id).read_bytes() == b"keep-both"
        for obj in (selected, first, snap):
            assert not cas.object_path(successor, obj.cas_id).exists()
    for root in (case.root, case.cas_root, successor):
        _absent(
            root, "erased-table-secret-F8A", "first-secret-7686", "second-secret-61BE", "erase.txt"
        )


def test_protected_owners_and_preflight_literals(tmp_path):
    case = Case(tmp_path / "custody")
    with case.open() as h:
        foreign = _file(case, h, "separate", case.source.read_bytes())
        with pytest.raises(n.NamespaceError, match="namespace-dependency-conflict"):
            cut.propose_cleanup(h, _id(), entry_ids=(foreign.entry_id,), exclusive=True)
        tid = _create(h)
        old = _file(case, h, "message.txt", b"old-file-3BFA")
        with pytest.raises(n.NamespaceError, match="namespace-access-denied"):
            cut.propose_cleanup(h, _id(), exclusive=False, entry_ids=(old.entry_id,))
        current = _file(case, h, None, b"current", entry=old.entry_id)
        row = t.write(h, _insert(tid, "literal " + old.cas_id))
        args = {"exclusive": True, "replaced_content_ids": (old.cas_id,)}
        with pytest.raises(n.NamespaceError, match="namespace-dependency-conflict"):
            cut.propose_cleanup(h, _id(), **args)
        assert t.get_row(h, tid, row.row_id).values["body"].endswith(old.cas_id)
        t.write(h, _edit(row, "clear"))
        p = cut.propose_cleanup(h, _id(), **args)
        assert p.request.args["selection"]["content_ids"] == [old.cas_id]
        assert not p.request.args["selection"]["entry_ids"]
        assert cas.require_object(case.cas_root, current.cas_id).read_bytes() == b"current"
