---
name: docs-writing
description: Use when creating, editing or reviewing Markdown, or when doc checks flag links or budgets.
---

# Write or change a document

Rules live in [NOTES-CONVENTIONS.md](../../../rules/NOTES-CONVENTIONS.md). This is the order to apply them. Nothing
here restates a value that page covers.

1. **Find the owner.** Search existing documents and code first. One owner per procedure or fact. Every other mention becomes a link.
2. **Decide it is prose.** Names, ids, paths, defaults, current model picks and counts stay in code or config. Tables and list cells count too. Prose carries only decisions a reader cannot infer.
3. **Place it.** Use the role table for the home and the cap.
4. **Write short and link.** Describe capability and the command, not instances. Cap sentences at 35 words and paragraphs or list items at 120. Never restate another document's sentence. Link the owner.
5. **Verify.** `python -m scripts.review.checks.layout` and `python -m scripts.review.checks.docs`, then confirm no deleted file or module is still named.

## Retire

6. **Retire.** Nonempty obsolete files move to `<repo>/trash` with provenance.

Report the outcome in the reply, not in a new document.
