"""Edit only synthetic messages in a disposable local namespace."""

from pathlib import Path
from tempfile import TemporaryDirectory

from namespace_demo import identity, initialize

from castle import cas, tables
from castle import namespace as n
from castle.namespace_environment import LocalSession


def main() -> None:
    with TemporaryDirectory() as tmp:
        base = Path(tmp).resolve()
        root, objects = base / "namespace", base / "objects"
        seed = base / "seed"
        seed.write_bytes(b"Disposable example")
        cas.ingest_file(objects, seed, "example")
        session = LocalSession(root, objects, base / "domain.lock", create_domain_lock=True)
        info = initialize(root, objects, session)
        with n.open_namespace(root, objects, session) as handle:
            tid = identity()
            create = tables.create_request(
                info, identity(), tid, info.root_id, "messages", (tables.Column("body"),), ("body",)
            )
            n.execute_namespace(handle, create, {})
            print("Each pair creates a new row and edits that row. An empty message is valid.")
            print("Enter /quit at either prompt to finish. Use sample text only.")
            while True:
                try:
                    body = input("New message > ")
                    if body == "/quit":
                        return
                    added = tables.write(
                        handle, tables.RowWrite(tid, 1, identity(), "insert", values={"body": body})
                    )
                    print(added.row_id, "version", added.version)
                    edit = input("Replacement > ")
                    if edit == "/quit":
                        return
                except EOFError:
                    return
                tables.write(
                    handle,
                    tables.RowWrite(
                        tid, 1, identity(), "update", added.row_id, added.version, {"body": edit}
                    ),
                )
                print("Current rows in insertion order")
                page = tables.select(handle, tid)
                while True:
                    for row in page.rows:
                        print(row.row_id, "version", row.version, repr(row.values["body"]))
                    if page.after is None:
                        break
                    page = tables.select(handle, tid, after=page.after)


if __name__ == "__main__":
    main()
