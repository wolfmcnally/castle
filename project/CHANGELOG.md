# Changelog

## 1.1.0

- Add `castle.tables.query` for bounded read-only SQL over explicit logical table aliases in one committed namespace snapshot. Return immutable `QueryResult` values with exact source scalars and public row identity, version and insertion position. Existing APIs, storage formats, writes and authorization are unchanged.
- Use existing insertion indexes for position seeks. Unindexed filters and joins consume finite work/time budgets; exhaustion refuses the whole result. SQL cannot access internal tables or mutate authority. See the [query contract](README.md#bounded-relational-queries) for limits and examples.

## 1.0.1

- Clean up temporary script environments and traces after repository tests. Namespace formats, live table behavior and cleanup operations are unchanged.

## 1.0.0

- Add named tables to the namespace library. Declare fixed columns, write conditional row changes with compact retry receipts, page through rows and discover changed keys. Rows hold current values. A row can link multiple distinct files under the same namespace.
- Add an explicit, exclusive cleanup operation for selected file appearances and replaced content. Independent references retain their bytes. Ordinary Delete still keeps history. Read the scope, snapshot requirements and recovery limits in the [library guide](README.md#live-tables-in-a-namespace).
- Open existing v2 file-only namespaces without migration. Before first use of a table, take a backup and upgrade all readers and recovery tools. Durable preparation of the first creation installs a table extension, even if the request later fails. Earlier readers refuse that format. The explicit migration for pre-v2 namespaces is unchanged.
- Establish the stable package baseline. Public calls, command defaults and existing supported saved data remain compatible. There is no table CLI or guarantee of secure physical erasure.

## 0.4.0

- Make ordinary namespace work cost what it touches. Open, admission, reads, metadata changes and content uploads validate only the records, rows and files they touch, so their work no longer grows with the namespace or the content store. Touched damage refuses and stops the handle; damage elsewhere is found when touched, by whole-sequence operations (excision, inventory, recovery, migration) or by explicit diagnosis.
- Add bounded reads: a revision probe with the store position, path resolution, paged directory listing, change discovery including deletions, explicit diagnosis and operation targets.
- Keep honest-fault protection on the upload path: a crash replay, a duplicate append, a lost namespace record or a restored older journal that repeats an event id is refused. Content excision keeps its whole-journal check. Deliberate tampering (a forged later-timestamped duplicate, a well-formed in-place rewrite of earlier journal lines, a coherent edit of an index row and its witness) is outside the threat model and is not claimed as detected on touch.
- Change the namespace database to format v2. A 0.3.0 namespace refuses `namespace-format-unsupported` until the operator runs the explicit migration `castle.namespace_migrate_v1.migrate_namespace_v1(namespace_root, cas_root, session, backup)`, which writes a verified backup, converts 0.3.0 publication receipts after verifying them and validates the whole result before commit. Ordinary open never migrates. Content-store journal and object formats are unchanged.
- Qualify on native macOS and arm64 Linux. Protected custody, hardware power loss and live-store adoption remain separate.

## 0.3.0

- Add explicit validated read-only namespace opening and reference shared-reader sessions, supporting existing reads and immutable snapshot inspection.
- Use read-only SQLite and shared ownership while excluding writers; refuse mutation, initialization, recovery and interrupted authority without repair. Preserve writer defaults and persisted formats.
- Qualify unchanged authority images, public mode/refusal boundaries, independent domain/coordinator/CAS locks and exact installed reader workflows on native macOS and arm64 Linux. Actual read-only mounted deployment, protected custody and hardware power loss remain separate.

## 0.2.1

- Keep logical Delete distinct from managed-content/metadata Excise; support content-free directory/name/metadata excision with an epoch advance through the existing recovery mechanism.
- Include deleted descendants and typed historical operation links in explicit cleanup closure. Add authorized typed historical inventory and side-effect-free closure preview, with conservative retained-content conflicts reported without automatic selection.
- Preserve unaffected historical snapshot outcomes across reopen by respecting preliminary versus full backing-content validation. Keep subsequent complete integrity checks and all root/identity/refusal boundaries.
- Qualify mixed/shared/deleted selections, unchanged-revision owner changes, content-free interruption/retry/concurrency and exact installed CLI/library workflows. No physical-media overwrite, external-copy erasure, new grants or live-store operation is implied.


## 0.2.0

- Add an explicitly initialized, serialized ACID namespace with typed requests/results, durable original-token retry/status and fail-closed recovery. Support browsing, directories, file/directory rename, move, whole-subtree duplication and logical deletion with stable identities and empty-directory preservation.
- Create and replace actual new immutable file bytes through owned CAS publication and interruption recovery before atomic namespace/reference/result commitment. Replacement preserves entry identity; copies share immutable content and remain independent namespace entries.
- Admit complete frozen folders atomically, capture deterministic explicit snapshots and inspect/export them to an absent caller-authorized directory. Preserve the distinction between a snapshot control manifest and file members, including empty folders and a file named snapshot.json.
- Coordinate explicit library-only epoch excision, retained-reference/snapshot redaction, fresh database replacement and original-root-bound forward recovery. Logical deletion, snapshot-catalog deletion and result expiry never imply garbage collection or confidential erasure.
- Expose the same typed contract through castle namespace, with saved requests, explicit roots/domain ownership, strict UTF-8 input, safe errors and unknown-outcome handling after failed output/interruption. Provide a runnable synthetic workflow and trusted unprotected Unix reference environment.
- Support the namespace on macOS/APFS and Linux, with deliberate Darwin-only clone/merge refusals on Linux and exact wheel/source-rebuilt installation checks. Release qualification results identify the actual platforms and limits. No new platform backend or dependency is introduced.

Privacy and qualification limits: names, metadata, history and stable identifiers remain in user-controlled stores. Content hashes and unsalted recovery-path commitments permit guessing/linkage. Explicit retry-result expiry after seven days removes logical payloads, not forensic residue. The reference session provides neither authentication nor encryption. Process loss and injected storage faults do not certify native VFS/device hardware power loss, physical erasure, protected custody or external copies. Publication, consumer adoption and live-store operations require separate authority; this entry records capability scope, not publication status.

## 0.1.1

- Preserve the object and journal once a journal append is attempted, including write, flush and synchronization failures. The ingest still fails and returns no success receipt; retained bytes allow diagnosis and recovery instead of being deleted after uncertain publication.
- Require a consistent strict journal, index and object inventory before ingest. Keep staging and operation-owned preappend cleanup under the stable journal lock, including immutable-file cleanup on macOS. Index rebuild synchronizes the current journal inode before reconstructing the derived cache and preserves remote metadata and provenance.
- Strengthen the existing failure-injection proofs and clarify recovery guidance. Partial journal tails, orphan objects, staging residue and missing bytes fail closed; index rebuild does not automatically adopt or remove these states or restore missing object bytes.
- Retain the 0.1.0 public API, CLI, persisted schema identifiers and platform capability scope. Namespace CRUD remains proposed documentation, not a delivered runtime feature.

Durability limits: a later successful synchronization, clean verification, rebuilt counts or reconstructed receipt does not prove bytes from an earlier failed write-back became durable. Keep the original failed ingest unconfirmed. This patch adds no persistent uncertain-write recovery protocol or power-loss qualification. Per-file admission scans the full journal, index and inventory and serializes staging; a concurrent SQLite reader checkpoint can cause a transient healthy-ingest refusal.

## 0.1.0

- Compact context-bound discriminators: `journal.v2`, `migration.v1` and `clone-order.v1`; runtime accepts only its current journal discriminator.
- Strict journal-v2 authority, SHA-256 content identities, sealed immutable objects, typed ingest receipts, deterministic journal union and a rebuildable SQLite query index.
- Portable macOS and Linux ingest, lookup, materialization, statistics, verification, index rebuild and CLI commands. Query connections close deterministically, including on failure.
- Darwin/APFS store cloning and merge with explicit unsupported-platform refusals and no byte-copy fallback for those operations.
- Explicit once-only v1 journal migration; ordinary runtime reads only v2.
- Offline store identity preparation, successor-epoch excision, predecessor retirement and forward recovery. Local receipts do not establish removal of original inputs, remote copies, backups or physical residue.
- A standalone Python 3.12+ package and CLI with a standard-library-only runtime and the included MIT license.

This entry defines the tagged release scope. GitHub Releases records the tested commit and inspected package hashes; package-registry publication is separate.
