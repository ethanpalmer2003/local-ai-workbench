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
  [unslop.py](checks/prose/unslop.py). Rules 13 and 19 are already owned by
  [typography.py](checks/prose/typography.py). The semicolon rule is owned by
  [semicolons.py](checks/style/semicolons.py).
- The remaining ids need tone or meaning and stay prose: 3, 10, 11, 12, 14, 15, 16, 17, 18, 24, 25,
  27, 28, 29, 30, 32 and 33.
- Rule 34 bans `owns` as a verb. Use `covers` or `holds`.
- [x] `technical-writing`: deterministic subset converted on 2026-12-14. One level-one heading per
  Markdown page, no `etc.`, no `(s)`, and no `simply`, `easy` or `quickly` in prose live in
  [technical_writing.py](checks/prose/technical_writing.py). Rhythm, mode, voice, sentence meaning,
  sentence-case headings and the tab-indent rule stay prose.
- [x] `no-comments`: already applied by [comments.py](checks/style/comments.py). The skill is a review
  workflow, not a new rule.

### [x] benchmark-checklist

- [x] `benchmark-checklist`: mostly covered with documented deviations. The timing contract,
  [kind_audit](audit/kind_audit.py), [minimality_audit](audit/minimality_audit.py),
  [uncited_numbers](audit/uncited_numbers.py) and `RequestSummary` median, minimum, maximum and
  range cover the tree-decidable and reporting parts. Repeat defaults stay capped at five, with
  quick screens below five. Alternating runners share one rotating order helper. Fixed-order
  runners stay fixed. Limiter, tuning and verdict rules stay live judgment.
- [x] Triage of the other 59 skills at `dc4938d`, 2026-12-14. Only `unslop` publishes stable
  numbered ids. Beyond `technical-writing`, no remaining skill adds a deterministic source or tree
  rule beyond rules already owned by a check. Everything else stays prose or a handoff procedure.

## Triage of the 59 remaining skills

- Converted above: `technical-writing` punctuation and wording map to
  [typography.py](checks/prose/typography.py), [semicolons.py](checks/style/semicolons.py) and
  [unslop.py](checks/prose/unslop.py), with heading jumps in [docs.py](checks/docs.py).
- Live or model-judged: `no-prose` runs a blinded model evaluation.
- Converted in part: `typescript-best-practices` gates `tsconfig.json` checkJs and TypeScript casts,
  logging and `any` in [typescript.py](checks/workbench/typescript.py), with Python analogues in type_casts and
  json_boundaries. `show-me-your-work` still needs a tracked decision log.
- Workflow or response prose, with no tracked-tree rule: `architect`, `arena`, `automate-me`, `blast-radius`, `bro`, `correct`, `create-formal-verification-skill`, `create-verification-skill`, `figure-it-out`, `how`, `in-your-own-words`, `interrogate`, `ketchup`, `ketchup-video`, `maintain-formal-verification-skill`. Also `maintain-verification-skill`, `make-bot-ui`, `poteto-help`, `poteto-mode`, `recall`, `reflect`, `reframe`, `setup-pstack`, `sharpen`, `statechart`, `swarm`, `tdd`, `teach` and `why`.
- Principles, prose only: `principle-attack-the-premise`, `principle-boundary-discipline`,
  `principle-build-the-lever`, `principle-encode-lessons-in-structure`,
  `principle-exhaust-the-design-space`, `principle-experience-first`, `principle-explain-the-number`,
  `principle-fix-root-causes`, `principle-foundational-thinking`,
  `principle-guard-the-context-window`, `principle-laziness-protocol`,
  `principle-make-operations-idempotent`, `principle-migrate-callers-then-delete-legacy-apis`,
  `principle-minimize-reader-load`, `principle-model-the-domain`,
  `principle-never-block-on-the-human`, `principle-outcome-oriented-execution`,
  `principle-prove-it-works`, `principle-redesign-from-first-principles`,
  `principle-separate-before-serializing-shared-state`, `principle-sequence-verifiable-units`,
  `principle-subtract-before-you-add`, `principle-test-behavior-not-implementation` and
  `principle-type-system-discipline`. `principle-explain-the-number` pairs with live benchmark
  evidence checks. The other 23 are design and verification judgment.

## Adding the next rule

Reopen a triage row only when a new deterministic rule appears or a conditional candidate becomes
active. A skill that maps to a live workflow stays a handoff procedure, not a checker. When a rule
needs repository names such as `scripts/`, `notes/` or `benchmarks/`, read them from the review
config described in [portability](PORTABILITY.md) rather than spelling them in the checker.
