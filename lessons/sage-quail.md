---
slug: sage-quail
title: Challenge an indexed operation with an ordinary linear scan
status: candidate
scope: local
proposed_surface: test
filed: 2026-12-18
source: kickoff
occurrences:
  - date: 2026-12-18
    ref: "namespace-live-tables CODE-F001"
---

An update probe counted SQLite instructions across admission and mutation. The fixed cost of admission hid a full scan over a hundred unrelated rows. The first fault inserted a cross join. It showed that the test could detect quadratic growth while leaving the more plausible linear regression undetected.

An isolated run with a linear predicate passed the original bound at 86 versus 53 callbacks. Ordinary updates took 55 versus 52. A bound on the difference caught the linear scan and passed the indexed path. Challenge the proof with the smallest realistic loss of the index, using an actual scan predicate. An unfiltered count can use SQLite's special counting instruction and give a misleading result.
