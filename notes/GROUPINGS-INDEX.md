# Groupings

Index only: it names the kinds of grouping, the work queues, and the owner of each, and the values live in
those files.

Four kinds of grouping answer four questions. **What is this?** is a label family, indexed below. **Where may it
live?** is placement, **when does it run and what may it start?** is the check/run taxonomy, and **how does a
session run?** is selection. Each has one owner and is listed at the end rather than duplicated here.

A label is a closed set of values that a second file reads, so the two must agree. It does not matter whether it
crosses folders: `run outcome` stays inside one benchmark helper that every writer calls, and `deferred` stays in its
registry. What makes either a family is that another file would otherwise restate the values.

## Choosing where a label lives

- Four mechanisms carry labels here, and the choice follows what the label does rather than where it
  is convenient to write it.
- This matches the established split between folders and faceted metadata.
- A folder holds one exclusive value and can drive settings inheritance.
- Independent facets belong in fields with controlled vocabularies, so items can be described along
  several dimensions at once.

| Mechanism | Use it when |
| --- | --- |
| Folder structure | Exclusive values stay stable, such as retention per outcome or component ownership. Keep the tree shallow with stable top facets |
| Field with a controlled vocabulary | The label describes the item and facets combine independently, or the record travels between owners. One preferred term per concept, enforced by the owner enum. |
| Registry mapping | The label joins two owners, such as a section heading classified by what starting it needs, where neither side should restate the other. |
| Filename or discovery convention | Tooling finds items by scanning names, as with `test_*.py` discovery and `GENERATED-` pages. The name is the lookup, so no second record may restate it. |

- One facet per mechanism. A folder level that also has to encode a second independent facet is the
  signal to move that facet into a field.
- Derive, do not duplicate. When the same label would sit in both a folder and a field, one side
  derives from the other. The derivation is stated once, as run outcome derives from its folder.
- Folder names are the expensive rename, because paths live in history, links, and external state. Only
  stable facets earn a level, and a new level must justify itself against the fields already recorded.
- A facet field costs every author of every record. Keep facets few, fill the mandatory ones from the
  owner where possible, and drop fields nothing filters on.

## Label families

The families fall into three scopes. Each family answers one question, and its owner holds the values.

### Models and weights

| Family | Decides | Owner |
| --- | --- | --- |
| Catalog category | Which specific model family an entry belongs to, and so which lookup, chat picker and display scope reads it | `CATEGORIES` in [catalog.py](../scripts/config/models/catalog.py). The values are in [catalog.json](../scripts/config/models/catalog.json) |
| Language tier | Which languages a model handles well | [model_languages.json](../scripts/config/models/model_languages.json) |
| Speech class | The speech floor a profile needs and a model declares | `SpeechClass` in [catalog.py](../scripts/config/models/catalog.py) |

### Engines and serving

| Family | Decides | Owner |
| --- | --- | --- |
| Engine status | Where an engine stands here: working, behind, paused, blocked, broken or untested | `EngineStatus` in [inference_engines.py](../scripts/config/shared/inference_engines.py). The records are in [inference_engines.yaml](../scripts/config/shared/inference_engines.yaml) |
| Engine build | Which build targets an engine supports: vulkan, rocm, cuda or hrx | `BUILD_KINDS` in [inference_engines.py](../scripts/config/shared/inference_engines.py). The records are in [inference_engines.yaml](../scripts/config/shared/inference_engines.yaml) |
| Workflow profile | Which speech, inference and media parts a framework must provide | `PROFILE_REQUIREMENTS` in [launcher_profiles.py](../scripts/config/launcher_profiles.py) |
| Delivery mode | How text arrives at a speech client: incremental, per segment, or once | [speech_delivery.py](../scripts/config/shared/speech_delivery.py) |

### Evidence and work

| Family | Decides | Owner |
| --- | --- | --- |
| Run outcome | Whether saved evidence counts as a decision | [paths.py](../scripts/benchmarks/shared/paths.py) |
| Evidence rung | How strong a passing engine and model result is, from serve to task | `Rung` in [evidence_ladder.py](../scripts/config/shared/evidence_ladder.py) |
| Evidence kind | Which run kinds map to the coding benchmark and task rungs | `TASK_KINDS` and `CODING_KINDS` in [evidence_ladder.py](../scripts/config/shared/evidence_ladder.py) |
| Test readiness | What evidence a profile under test already has | [coverage.py](../scripts/benchmarks/speech/asr/coverage.py) |
| Test runner | Which harness would test a profile | [coverage.py](../scripts/benchmarks/speech/asr/coverage.py) |
| Deferred | What kind of thing is parked, why this host parks it (one specific cause: a kind such as `capacity` plus its detail), and what would unpark it | `DeferredKind` and `Cause` in [deferred.py](../scripts/config/shared/deferred.py). The records are in [deferred.yaml](../scripts/config/shared/deferred.yaml) |
| Fix state | Whether a local HRX fix is applied, needed, drifted or missing | `FixState` in [fixes.py](../scripts/download/frameworks/llamacpp/hrx/fixes.py) |

## Specifics today

The general families above are instanced in a few concrete scopes. Anything not listed here uses the general
family directly at its owner.

| Specific scope | General families it instances |
| --- | --- |
| ASR profiles in [coverage.py](../scripts/benchmarks/speech/asr/coverage.py) | Test readiness and Test runner, as per-engine runner and status strings |
| Model catalog entries | Catalog category, Language tier, and Speech class |
| LLM engines | Engine status, Engine build |
| Speech clients | Delivery mode |
| Saved benchmark runs | Run outcome |
| Parked work | Deferred |

A new family adds a row to its scope group above and a constant beside its owner, and the
[vocabulary test](../scripts/tests/cases/shared/gate/test_label_vocabulary.py) keeps both honest.
The [taxonomy gate](../scripts/review/registries/taxonomies.py) discovers module-level slug collections and string
enums under `scripts/` outside tests. Each must match a registered owner taxonomy or a named non-label exception,
so a new vocabulary cannot skip the overlap check.

## Work queues

Pending work is recorded in six places. [work_queues.py](../scripts/review/registries/work_queues.py) is the registry
owner: it reads each queue's states from the queue itself, section headings in the documents and the enums in
the data files. It also classifies each section by what starting it needs: self, authorization, decision, or
external condition.

- `notes/TODO.md` holds decided work, and its states are its three section headings.
- `.agents/skills/custom/failure-modes/SKILL.md` holds process failures, and its states are Guarded and Unguarded.
- `notes/UPSTREAM-INDEX.md` holds upstream symptoms, and its states are its two section headings (`Fixed locally` and `No local fix`).
- `scripts/config/shared/deferred.yaml` holds parked things, and its states are `DeferredKind` and `CauseKind`.
- `scripts/config/shared/linux/linux_work.yaml` holds Linux work, in the same states as deferred.

### scripts/config/shared/inference_engines.yaml holds engine st

- `scripts/config/shared/inference_engines.yaml` holds engine standings, and its states are `EngineStatus`.

## The other three kinds

- **Placement**: a component key picks the folder, a folder role says what may sit there, and a
  document role picks a page's home and word cap. One meaning per path, so no per-file label set
  exists. [folder rules](../.agents/rules/FOLDERS.md), [document roles](../.agents/rules/NOTES-CONVENTIONS.md).
- Values live in `COMPONENTS` and the mirror audit. This index names the owners. It does not copy
  paths, component lists, declared mirrors or framework groups, so a rename cannot make it stale.
- **Check and run**: check levels give stage cost and timing, suites give what tests may start, capability rows give runner time and matrix half. [checks](../.agents/rules/CHECKS.md), [native_suites.py](../scripts/tests/shared/native_suites.py), [capability_matrix.py](../scripts/tools/reporting/capability_matrix.py).
- **Selection**: a service mode, an engine or model choice, a service policy and the launcher's `--usage-profile` say
  how one session runs. Their values appear only where they are defined and imported, so no second file restates
  them. [launcher_base.py](../scripts/config/launcher_base.py), [launcher_profiles.py](../scripts/config/launcher_profiles.py), [launcher_speech.py](../scripts/config/launcher_speech.py), `USAGE_PROFILES` in `launcher_profiles.py`.

## Not a vocabulary

- **Row fields.** A capability row's deferral reason is a field of one owner's table. Only the deferral concept is a
  family, because the parked-work page lists the same things.
- **Run status** (`completed`, `failed`, `passed`). Each writer sets its own today, so there is no agreed vocabulary
  to point at. Outcome is the label that carries meaning.

## Boundary calls

- A budget class is not a suite: capability rows are opt-in work with recorded evidence, while every test belongs to
  a suite by what it is allowed to start. Both are check/run, not labels.
- A page carries a role, not a label list. Role follows folder and basename, and the gate rejects forbidden homes, so placement shares the role table.
- A profile requirement is not a default: requirements say what a framework must offer, the shipped stacks say which
  models this workspace runs.
- Values stay in their owner. A constant holds a fixed set. A data file holds rows that carry the
  value themselves (deferred records, language tiers). This page only indexes which is which. A second
  machine-readable copy would drift from the constant that enforces it, and the owners are already importable.
- A page that does restate a data file's values names that file as the owner and is regenerated, never hand-edited. A
  page that merely explains the values is prose over the data, not a copy of it.

### General before specific. Every

- General before specific. Every helper, restriction, benchmark tool, and document should first be
  asked whether its mechanism applies across domains or only inside one. Mechanisms that name no
  domain live at the general owner (a role-shared folder, `scripts/shared/`, or a general guide),
  and domain guides and folders carry only their specifics below that.
- A concept instanced in one domain today stays with that domain and is promoted to a general owner
  when a second domain needs the same mechanism, not before. General documents state rules without
  domain examples.
