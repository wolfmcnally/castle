---
title: Finalize SQLite cursors explicitly when callers may retain refusal exceptions
scope: local
proposed_surface: skill
source: kickoff
slug: interesting-chachalaca
status: candidate
filed: '2026-12-19'
occurrences:
- date: '2026-12-19'
  ref: bounded-relational-reads CODE-F001 and retained row/result-byte refusal regression
---

A bounded read closed its private connection but finalized the cursor only on success. A Python-side row or byte refusal retained the cursor through the exception traceback. SQLite close_v2 left a live read transaction until finalization, so the next authorized write failed COMMIT and latched the handle. Tests that dropped the exception immediately missed this.

Containment: the preliminary artifact was explicitly superseded before final qualification, and the failure was reproduced on disposable data before correction. Correction: finalize the cursor in finally before closing the private connection, including refusal paths. The amended proof retains both row and byte refusal exceptions across subsequent writes; it was red before the fix and was witnessed red again with finalization omitted. No existing writer or storage protocol changed. Prevention candidate: test resource cleanup while the error remains reachable, including through a Future or error wrapper, rather than relying on garbage collection timing.
