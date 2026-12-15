# Libraries behind the gate

Which checks run through a maintained tool, which are this repository's own vocabulary, and the library each hand-rolled check was compared against.

## Delegated

| Job | Tool |
| --- | --- |
| Lint, formatting and the McCabe limit | ruff |
| Dead definitions and unreachable blocks | vulture |
| Type contracts | basedpyright |
| Checked JS/TS types | typescript (`tsc` over `tsconfig.json`) |
| Misspellings | codespell |
| Declared versus imported dependencies | deptry, `packaging`, `importlib.metadata` |
| Installed-package advisories | pip-audit |
| Lock versus `pyproject.toml` | uv |
| The model-free suite | pytest |

`package_audit.py` wraps the dependency tools and `__main__.py` wraps the rest. Nothing else runs a subprocess for a job a library already does. The private scan of the tree runs through the overlay, so the tree holds no subprocess wrapper for it.

## Policy

A library cannot know this repository's vocabulary, so these read the tree directly:

- `layout.py`, `docs.py`, `file_sets.py`: folder roles, document roles and budgets, pointer policy, the tracked, maintained, text and changed file sets.
- `spellings.py`: the American forms this repository writes, on top of codespell's typos.
- `network_timeouts.py`: a source rule over `urllib`, `requests` and `http.client` calls.
- `model_references.py`, `frontend_wiring.py`, `overlay_access.py`: catalog ids, DOM ids and settings keys, overlay path ownership.
- `comments.py`, `typography.py`, `semicolons.py`: shapes no linter is configured for.

## Compared and declined

| Check | Library | Why the check stays |
| --- | --- | --- |
| a definition scan of its own | vulture | Replaced. A hand-rolled mention count reported 0 findings on 463 files, while vulture at 60% found the two that were real (`live.capable`, `SdcppProxyRequestLora`), flagged only because a comment or a docstring named them. What stays this repository's is the policy in `dead_code.py`: `unused function`, `unused class` and unreachable code are findings, and the other 177 lines are not, because protocol attributes (`close_connection`, `daemon_threads`, `LimitFlags`), method overrides (`do_GET`, `log_message`) and exported catalog constants are read by a library or another process rather than by a call this scan can see. |
| `comments.py` | eradicate | Measured: 0 findings on the maintained files, because `comments.py` rejects every Python comment except a first-line shebang. Nothing to adopt. |
| the overlay's private audit | detect-secrets, gitleaks | The terms come from the overlay, and the scan covers history. Both tools read a baseline stored in the tree. |
| `docs.py` links | a Markdown parser | Resolving a link is about forty lines. The work is role, budget and pointer policy. |
| `similarity.py` | a text-difference library | The duplicate check compares embeddings from the local model, not strings. |
| a verbosity rule | vale 3.27 with `Voices`, `AiTells`, `Readability` | Measured: 3,551 alerts untuned, dominated by `Readability.Polysyllables` (2,033) and document scores on technical prose, plus `Voices.ColonReveal` (143) and `AiTells.FilePath` (138), which are this repository's deliberate style. Tuned to the style's own rules with a vocab for product names: 11 alerts over 141 documents, and 10 were wording that is literal here (`elevate` as privilege, `this page` in a sentence rather than a link). One real hit, `robust` in a dated leaderboard snapshot. Vale is a 10.6 MB binary outside uv and syncs styles from GitHub, so the check would need its own download path for a one-in-141 yield. |
| `comments.py` | vale `Comments` style | It checks comment shapes across the languages Vale extracts comments from, narrower than `comments.py`, which bans Python comments outright. |

An adoption is worth it when the library replaces policy, not when it replaces twenty lines beside it.
