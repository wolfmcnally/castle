---
slug: brave-cricket
title: Try the live table example with disposable text
status: pending
category: usability
urgency: low
blocks:
  - Human acceptance of the example and row editing experience only
filed: 2026-12-18
needed_at: When reviewing the live table interface
source: kickoff
refs:
  - plan/phases/namespace-live-tables.md
  - project/examples/live_tables.py
---

Run this from the repository root.

```bash
./bin/python project/examples/live_tables.py
```

Use made-up text. Edit one message, try a second copy of a message and then an empty replacement. The edited row should keep its identity and show the new version. Separate messages should have different identities. Enter `/quit` to finish. The example uses a temporary directory.

Please judge whether the ordering, prompts and changed values make sense. The automated run exercised the example with scripted input. This judgment has no bearing on permission to use real stores.
