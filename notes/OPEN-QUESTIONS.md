# Open questions

Decisions not yet made, grouped by area. Settled principles keep their reasons in [resolved
questions](OPEN-QUESTIONS-RESOLVED.md). A niche question, once resolved, is removed everywhere.
Agreed work lives in [TODO](TODO.md).

## Unresolved

- **An operating-system backstop for the deep-scan rule.** The profile guard in
  `runs/state/plugins/guard-deep-scan` refuses a scan under or above the ignored trees and derives those
  names from the ignore files, but it binds only harnesses that load it. Options: an ACL that denies
  the agent process read access to `data/` and `frameworks/`, which no tool call can bypass and needs a fresh
  shell as the agent's user to prove. An ACL that allows only named subpaths, which is narrower but needs the
  same proof. Or keep the guard as the only rule and accept that another harness can walk those trees. The
  first two change permissions on 320 GB, so the decision comes first.
- **How a run should be laid out on disk.** A run currently sits at `<root>/<area>/<case>/<outcome>/<epoch-id>/`, while the trash uses `YYYY-MM-DD` folders. Options: a date folder per run (`.../<outcome>/<YYYY-MM-DD>/<id>/`) so retention reads as calendar time and a whole day prunes at once. A build folder keyed on the engine commit (`.../<commit>/<id>/`) so a comparison across builds sits together and a superseded build is one folder. Or keep the flat shape and let `cleanup.py` own the rule, which is what happens today. Either change moves every new run path. Historical paths stay because a tracked document may cite them.
- **Making parking follow the host.** A parking record states why this machine parks something: a raw hardware
  shortfall such as Drama 3, an OS or GPU-vendor limit such as the Linux-only ExLlama engines, or a measured loss
  such as the RDNA builds. The registry assumes Windows on one AMD card, so a reader on another host cannot tell
  which entries apply. Options: record the condition each entry is parked against (OS, GPU vendor or class, memory)
  and resolve it at run time. Probe the machine when a launcher starts (`nvidia-smi`/`rocm-smi`, free VRAM). Or keep
  the static registry and document its host, which is today. No work starts without a second host.
- **A decision model, local or remote.** The coding setup has no adjudicator: a model that grades answers could
  run locally beside Pi or remotely as DeepSeek V4.1 Flash under DeepSeek Harness. Local keeps the loop offline
  but shares the GPU. Remote reaches a stronger model at no VRAM cost and adds a network call per decision.
  Neither is measured.
- **Whether the nested-calls screen should ever fail.** It is report-only today: candidates are measured
  repo-wide for direct argument nesting at least 3 deep with at least 2 repo-defined calls, and builder
  patterns legitimately chain calls this repo defines. Options: keep report-only and review candidates by
  hand, fail the gate on new candidates over a stated depth, or drop the screen.
  [Nested calls](../scripts/review/checks/nested_calls.py).
- A decision that would change work is added here with its options.

## Superseded

A replacement is measured and clearly ahead while the older option still works and stays installed. An
entry leaves when that option is retired or the evidence stops holding, so a row here means "waiting to
be dropped", not "undecided".

## Deferred

One index of everything parked: [deferred.yaml](../scripts/config/shared/deferred.yaml), and of every LLM
inference engine: [inference_engines.yaml](../scripts/config/shared/inference_engines.yaml).

### OS limits

Windows is the only supported host, so anything that needs another operating system waits here rather than in the TODO, where it would sit as work that cannot start.

- **Linux-only engines.** TabbyAPI with ExLlamaV3, the nasone32 Strata EXL3 fork and radiance need a
  Linux host with ROCm and publish no Windows route. EXL2/EXL3 weights are not GGUF. Each row carries
  the date its claim was read in [the engine roster](../scripts/config/shared/inference_engines.yaml).
  Re-read the upstream install page when a release is newer than that date.
- **Nothing else is known to be blocked.** A test or launcher that names a platform limit adds the entry here with its evidence.

### Model availability

- **Speech-to-speech models.** Not tested, and no open-weight candidate is known: the
  [comparison](https://artificialanalysis.ai/speech-to-speech) covers hosted systems, while a local candidate
  would have to fit the practice flow. Revisit when one appears. The practice stack speaks from text, so
  this would change the pipeline rather than a setting.

### Visibility

- **Repositories.** This repository is public since 2026-11-11 but unshared: it is visible for reference only, not published for external use. It makes no support, compatibility or stable-interface promise. The local overlay stays out of git.
