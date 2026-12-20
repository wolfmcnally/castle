---
id: bounded-relational-reads
title: Bounded relational reads of live tables
order: '16'
parent: null
depends_on:
- namespace-live-tables
informs: []
review_lane: full
evidence_lane: full
---

# Bounded relational reads of live tables

## Goal

Add the smallest public read-only relational query over explicitly bound live tables in one namespace, targeting Castle 1.1.0. Preserve current writes, ACID, authorization, storage formats and old phase records. Use synthetic local stores. The operator authorized planning, ordinary independent advice and implementation, with no push, tag or release until coordinated exact qualification.

## Brief refs

- [Current table authority](../../briefs/coordinated-namespace-crud.md#26-live-tables-and-scoped-cleanup)
- [Namespace table ownership](../../briefs/cas-api.md#optional-namespace-tables-and-ownership)

## Decomposition and decisions

One additive library operation owns SQL admission, projection, bounded execution and complete immutable results. No new service, second persisted copy, schema/index migration, credentials, grants, policy change, raw connection/cursor export or consuming-workspace import. No separate snapshot API: a query observes one consistent committed state under existing admission serialization. Position ranges refer to immutable insertion position; timestamp columns remain ordinary user data and may require bounded scans. No SQL parser or second planner.

The proposed interface is `castle.tables.query(handle, statement, parameters=(), *, tables, max_rows=1000) -> QueryResult`. Bind explicit SQL aliases to logical table UUIDs. Expose every fixed logical column and public row identity/version/insertion position. Preserve existing names through documented deterministic metadata collision handling. Support bounded SELECT, positional scalar parameters, practical comparisons, ordering, aggregates, joins and subqueries through SQLite. Reject unavailable engine capabilities and effects outside the read operation. Limits are finite, documented, and fail without partial results or silent truncation. Ordinary latest/before/after insertion-position reads use existing indexed seeks; sparse/tombstoned ranges remain subject to the work budget. No promise of indexed timestamp predicates.

Exact public metadata names, result types, caps and defensive SQL isolation are settled in the implementation plan and independently advised before production code. The operator's authorization covers ordinary engineering choices within this interface and preserves a reconciliation stop if storage, policy or access changes prove necessary. KISS/DRY/YAGNI applies to the primary and required reviewers.

## Deliverables

- Add typed immutable query results and a single bounded public query over explicit authorized logical table bindings in one namespace.
- Isolate SQL from internal authority and writer state, retaining existing read/read-result authorization and committed snapshot semantics.
- Document the public contract, metadata names, position versus timestamp semantics and limits; prepare compatible 1.1.0 package metadata without publication.
- Prove functional behavior, refusal cleanup, consistency and measured source visits at two table sizes through the normal local checks.

## Acceptance

- Query typed text/integer/boolean/nullable data with quoted names, embedded NUL, stable metadata, collisions, empty results, joins, aggregates and subqueries. Preserve projection order and duplicate result column names. Source text/integers remain exact; SQL aggregate real values are finite.
- Measure actual source visits and engine work for latest 50, 50 before and 50 after a middle insertion position at two sizes including 4096 rows. Ordinary position seeks must avoid complete table walks or export. Exercise unindexed half-open timestamp ranges with out-of-order repeated timestamps and exact endpoints; complete matches or explicit budget refusal, never truncation.
- With explicit synchronization, race reads with inserts/edits and membership changes, demonstrating one committed snapshot and read-result revocation. Retain identity/version/position after updates. Exercise erase, table retirement, database replacement and reopen.
- Refuse mutations, multiple statements, internal/foreign tables, connection/filesystem controls and unsupported functions. Bound SQL/parameters/aliases/result rows/result bytes/source visits/VM work/time. Failure returns safe existing namespace errors, exposes no SQL/value details and leaves subsequent reads/writes usable. Connections/cursors never escape.
- Explicit read-only reopen changes no managed file inventory or bytes. Existing table, namespace, replacement and package compatibility proofs pass. Focused checks precede independent code advice; changed-path candidate qualification and one final bare full gate remain required. Local functional checks are authorized.

User Demo: N/A — this library-only operation has deterministic executable examples and no new interactive or perceptual surface. Product usability and any release remain the operator's judgment.
