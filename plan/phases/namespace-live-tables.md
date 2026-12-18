---
id: namespace-live-tables
title: Live tables and scoped namespace cleanup
order: '15'
parent: null
depends_on:
- incremental-content-publication
- delete-excise-correction
informs: []
review_lane: full
evidence_lane: full
---

# Live tables and scoped namespace cleanup

## Goal

Give a coordinated local namespace an optional table entry with current row values, immutable identities and inexpensive idempotent edits. A caller that owns the storage can retire only the file content that a selected removal or replacement makes unnecessary. Preserve ordinary Delete, explicit Excise, supported file-only data and all authorization boundaries.

## Brief refs

- [Live table authority and lifecycle](../../briefs/coordinated-namespace-crud.md#26-live-tables-and-scoped-cleanup)
- [Caller closure](../../briefs/coordinated-namespace-crud.md#22-delete-and-excise-caller-closure)
- [CAS boundary](../../briefs/cas-api.md#optional-namespace-tables-and-ownership)

## Decomposition and decisions

This is one storage contract. Row lifetime, file associations, operation redaction and reconstruction must agree before a library caller can use the feature safely. The operator authorized this extension and a stable 1.0.0 release on the existing public destination. Release preparation, final package inspection, tag and publication follow the verified implementation. No changes to the generic store's retention defaults, no copying or migration of real stores, no networking, indexing service, provider calls, UI, external backup deletion or physical-device erasure. Use disposable data throughout.

## Deliverables

- Add an opt-in table entry and typed library operations for fixed columns, conditional row changes, search selection, stable ordered reads, multiple file links and compact replay receipts.
- Preserve current state and pending work across reopen, table copy and namespace replacement. Remove selected records and redact their replays while preserving unrelated owners.
- Give exclusive callers a checked way to propose scoped excision and identify shared or independent content. Preserve the explicit execution and recovery boundary.
- Document supported formats, behavior, operational limits and a runnable synthetic example. Exercise the affected public boundaries, storage, crash recovery, compatibility and cost.

## Acceptance

- A table occupies one ordinary name and entry slot. Live rows consume no file slots. Reopen after a committed edit, observe the latest typed values and replay an earlier operation without restoring old data. A changed payload conflicts. Validate wrong types, stale row and schema versions, and stable pagination under concurrent mutations.
- Race same-version edits under one admitted handle. Different rows can be changed independently. Verify committed work remains discoverable without a second write. Repeated edits do not archive the values or force a scan of unrelated rows. Show separately what grows with operation count.
- Exercise several linked files and independently shared bytes. Verify names follow file identity. Refuse ambiguous replacement or deletion of a linked file. A table copy has independent current values. Purging a row or table redacts its operation outcomes and leaves unrelated data correct, even after fresh database reconstruction. Inspect closed managed files for removed sentinels.
- Test selection and actual execution against a mixed store with historical entries, retained snapshots, conflicting references, shared and last-owner data. Reject unsafe ownership before destructive work. Verify exact authorized closure after reopen and across an interrupted cutover. Retain existing logical delete and explicit excision behavior for ordinary callers.
- Exercise a file-only 0.4.0 namespace or faithful fixture without conversion, and demonstrate that a 0.4.0 reader safely refuses a table-enabled store. Read-only access must not write. Keep package contracts and existing checks green.

User Demo: Run `./bin/python project/examples/live_tables.py` to try the temporary example. Enter a message, change it, then try an empty message. Inspect which row and version changed and whether the original text remains visible. Try repeated messages to see whether they remain separately addressable. The example must operate only inside its own temporary directory. Usability remains for the operator.
