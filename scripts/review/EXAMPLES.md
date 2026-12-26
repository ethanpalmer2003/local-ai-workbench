# What each check catches

One mistake per check, its message template and fix. Lines start with `[FAIL]`.

| Check | Mistake | Prints | Fix |
| --- | --- | --- | --- |
| layout | a file in a folder no component covers | `Unregistered component folder: ...` | register the folder, or move the file under its component |
| owned_tokens | a second module spells a literal one module covers | `... appears in ...; owner is ...` | call the helper that covers it, such as `consent.take(args)` |
| one_way | renamed copy or same-verb writers for one private store | `share one AST shape` ... `keep one writer` | keep one owner |
| option_sprawl | one option read or defaulted in more than one place | `is read in ... places: ...; keep one reader` | call the single owner, or keep one default |
| visibility_audit | a public function without a caller, or a private one called across modules | `make private` ... `make public` | make it private or public, or move the helper |
| duplicates | any block of duplicated logic | jscpd names the pair and block count | fold the block into one implementation |
| model_lookups | an inline models_for lookup filtering on group or filename | `inline models_for lookup duplicates catalog helpers` | call `first_by_filename_prefix` or iterate `models_for` plainly |
| docs | a guide past its word cap | `... words exceeds ...` | move the procedure to its owner |
| ruff | an unsorted import block | ruff names the rule and the line | `ruff check --fix` |
| basedpyright | an argument of the wrong type | basedpyright names the argument and its type | fix the annotation or the call |
| model_references | a reference no catalog model resolves | names the model label or filename and its owner | point the runtime at the catalog label or filename |
| frontend_wiring | a DOM id a script reads but the page never defines | `... unknown element id ...` | add the element or correct the id |
| annotations | a five-part tuple spelled inline in a signature | `... atoms, depth ... union members` | name the record in a NamedTuple or dataclass |
| bare_any | a parameter or return annotated exactly `Any` | `: Any` | name the real type, or `object` for an opaque value |
| type_casts | a `typing.cast` call outside the tests tree | `Type casts` | narrow with `isinstance`, a callable check or a validated boundary object |
| json_boundaries | parsed JSON read as a container before an `isinstance` check | `JSON boundaries` | narrow the parsed payload with `isinstance` or validate it at the boundary |
| typescript | a JS/TS type error, lint error, or banned cast, `any` or `console.log` in TS | `TypeScript:` | fix the type, JSDoc or lint finding, or the TypeScript practice rule |

## Style, prose and dead-code checks

| Check | Mistake | Prints | Fix |
| --- | --- | --- | --- |
| line_length | a wrappable line over 120 characters | `characters (` | wrap prose and code. Templates and long tokens are exempt |
| inventory_code | an inline `# noqa`, or a folder over 20 direct files | `Inline suppression: ...` | move it into `pyproject.toml`, or split the folder |
| typography | an em dash or curly quote in shipped text | `em-dash` | use a comma or a plain hyphen |
| yaml_style | a quoted YAML scalar plain YAML reads the same, or a `.yml` name no tool covers | `unnecessary double quotes` | write it plain, double quotes only when required, `.yaml` unless tool-owned |
| semicolons | a semicolon in prose or a docstring | `prose semicolon line(s)` | split it into two sentences |
| unslop | a deterministic AI prose tell | `deterministic prose tell` | rewrite the line with the concrete word or fact |
| technical_writing | two h1 headings, a missing h1, or `etc.`, `(s)`, `simply`, `easy` or `quickly` in prose | `technical-writing ...` | use one h1 and rewrite the line |
| comments | any Python comment except a first-line shebang | `... comment (...)` | put the rationale in a docstring or a name |
| docstrings | a docstring over 99 words, a long sentence or an orphan paragraph | `docstring has ... words, limit` ... `docstring sentence` ... `orphan paragraph` | shorten or split it, or merge the paragraph into a neighbor |
| prose_economy | a long sentence, paragraph, line or duplicate prose | `sentence has ... words, limit` ... `has` ... `wrap the prose` | split or merge the prose into one owner |
| commit_message | a long or sloppy commit message | `subject has ... characters, limit` ... `body has` ... `unslop rule` | shorten the message or rewrite the flagged line |
| skip_policy | a skip without an explicit non-empty reason | `needs a non-empty skip reason` | give each skip a reason |
| version_pins | an exact pin with no documented reason | `has no reason in` | add a reason to [PINS](../../notes/PINS.md) or drop the pin |
| message_durability | a stale blocker reference or restated push window | `Message durability: ... finding(s)` | point to the owner or derive it |
| spellings | a British spelling | `... -> ...` | use the American form |
| dead_code | a function nothing references | vulture names the definition, its line and the confidence | delete it |
| package_audit | an import with no declaration, or a stale lock | deptry names the package and the rule | declare it and run `uv lock` |
| network_timeouts | an HTTP call without `timeout=` | `... HTTP call without a timeout` | pass a timeout |
| overlay_access | a module resolves the overlay path itself | `... Call local_overlay instead` | call `local_overlay` |
| similarity | a renamed copy of a function | names the pair, the score and the function names | fold both into one owner |

Run a check alone: `python -m scripts.review.checks.layout`. A new check adds a row here. The
case module checks it.
