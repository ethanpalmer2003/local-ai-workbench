---
name: audit
description: Use when asked to audit the repo for a class of problems, before deciding on a check.
---

# Audit

Search first, judge second, determinize third. The order matters: semantic search finds candidates
a human would not grep for, reading verifies them, and a rule replaces judgment where a rule works.

1. **Find candidates semantically.** Use System One semantic search (`decision_find` where the
   decisions plugin exposes it) or the graph/code indexes to locate where the problem class is
   discussed or handled. Do not start with a blind whole-tree read.
2. **Screen with System One where volume is large.** Send candidate sites to the decision endpoint
   as typed questions. Treat its answers as a recall-first screen: high confidence still needs
   step 3, and a clean screen proves nothing on its own.
3. **Verify by reading.** Read each flagged site with its callers. A snippet alone cannot tell
   client input from internal plumbing, and a verdict without caller context is not evidence.
4. **Determinize what a rule can decide.** If the verified pattern is decidable by a deterministic
   check, build that check under `scripts/review/` and gate on it. Judgment calls that no rule
   decides stay human, with the System One screen as triage aid only, never as a gate verdict.
5. **Backtest before believing value.** A clean current tree measures nothing. Replay the screen
   against a historical snapshot (pre-fix blobs via `git show`) and score it against what was
   actually fixed afterward.
