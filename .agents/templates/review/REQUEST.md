# Review request

Paste this and attach the bundle folder. `HANDOFF.md` beside it describes the tree.

## What to do

1. Read `HANDOFF.md`.
2. Read these files in full. The paths are relative to the repository root, so a reviewer holding the
   checkout opens them there. One without it needs their contents pasted in before the review starts:

{{files}}

3. Review them the way you would review any codebase, from your own knowledge of design, naming,
   error handling, data flow and testability. The ranking and metrics in the brief say where the weight
   sits, not what to look for.
4. Where a judgment needs this project's own conventions and you have the repository, they are in
   `.agents/rules/CODE.md`, document budgets in `.agents/rules/NOTES-CONVENTIONS.md`, and folder
   contracts in `.agents/rules/FOLDERS.md`. Apply them. They are not the review's scope. Without the
   repository, judge by what the code itself shows and say when a convention is what you lack.
5. `.agents/skills/third-party/code-review/SKILL.md` offers a reviewer role and an answer shape. Take
   it into account rather than treat it as the whole rubric. Your own judgment decides what matters.

## What not to spend the review on

These exclude what a deterministic rule already settles and keep the effort focused. They do not
bound what you may propose. A different design, a new abstraction, a library this repository does not
have, a missing test or a rule it should adopt are all fair findings.

1. Do not report what a deterministic check already fails on: formatting, lint, spelling, ASCII
   punctuation, duplicate blocks, line and file length, folder caps, dead code, type errors. If one of
   those rules is itself wrong, say so once.
2. Do not restate the brief, and keep strengths to the ones a decision depends on.
3. Do not hedge. A finding names a file, a line and a concrete change, or it is not a finding.
4. Do not write patches or diffs. Name the change. The light model applies it.
5. Do not read past the listed files unless one of them proves the answer needs another. Name that file
   and why.

### Do not report a

6. Do not report a deliberate trade-off as a defect. A silent handler or a long function that is
   commented as intended is deliberate: say so, and mark any rule you propose that has no precedent here.

## How to answer

Follow the answer shape in `.agents/skills/third-party/code-review/SKILL.md` where it fits. Say per
finding whether it is a defect or deliberate, and where the shape does not fit, answer in your own way.
Include an engineering-balance check: name any over- or under-engineered choice with one concrete pro
and one concrete con each, and leave the decision to the reader.
