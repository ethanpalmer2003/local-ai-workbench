# Converting pstack skills to deterministic rules

Source: [pstack skills](https://github.com/backnotprop/pstack/tree/main/skills), read on 2026-12-14 at
commit `dc4938d`.

A pstack rule becomes a repository rule only when source text or the tracked tree can decide it
without a model or a live service. A rule that needs meaning, tone, priority or a reader's judgment
stays prose. Rule ids stay stable, so a checker names the pstack id and an exception never becomes a
new rule.

## Conversion order

1. Copy every rule id and its exceptions from the skill. Do not merge two ids into one check.
2. Decide the home. One file of prose goes in `checks/`. A rule over the tracked tree or config goes
   in `audit/`. A rule that needs judgment stays out of the gate.
3. Make the rule generic before adding repository names. The text extractor, suffix set and path
   roots belong in shared review code, not in the checker.
4. Add one positive case, one exception case and one false-positive case. Run the single test file.
5. Run the scoped gate. Check the skill off only after the full gate passes.

## Where a rule lives

| Rule shape | Home | Example |
| --- | --- | --- |
| One source file, text or AST | `checks/<name>.py` | prose vocabulary, annotation shape |
| Tracked tree or configuration | `audit/<name>.py` | folder taxonomy, runner shape |
| Live, paid or model-judged | not gated | benchmark quality, agent behavior |

## Status

- [x] `unslop`: deterministic conversion complete. Rules 5, 7, 8, 9, 20, 22, 23, 26 and 31 live in
  [unslop.py](checks/unslop.py). Rules 13 and 19 are already owned by
  [typography.py](checks/typography.py). The semicolon rule is owned by
  [semicolons.py](checks/semicolons.py). The remaining ids need tone or meaning and stay prose:
  3, 10, 11, 12, 14, 15, 16, 17, 18, 24, 25, 27, 28, 29, 30, 32 and 33.
- [ ] Other pstack skills: not triaged. The next pass reads a skill, records its rule ids and
  classifies each one before code changes. The backlog entry is in [TODO](../../notes/TODO.md).

## Adding the next skill

Start with the skills that map to an existing owner: comments, prose, technical writing, verification
and number evidence. A skill that maps to a live workflow stays a handoff procedure, not a checker.
When a rule needs repository names such as `scripts/`, `notes/` or `benchmarks/`, read them from the
review config described in [portability](PORTABILITY.md) rather than spelling them in the checker.
