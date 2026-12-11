# No-input TODO results

Concise outcomes from the no-input TODO batch, newest first. Durations are
wall-clock for the work described, not the TODO estimates.

- 2026-12-10 encoder judge area: `data/output/video/judgment/` now holds clips
  that wait on a viewing judgment, protected from run-evidence pruning. Cleanup
  keeps the newest two generation folders per case and trashes the rest, so a
  regenerated pair replaces older generations instead of accumulating. The
  encoder clips still need regenerating into `encoder-pair/`, then the user
  judges. The earlier blocked entry for this pair stays below as the record of
  why the area exists.
- 2026-12-10 encoder pair judge: blocked. The two 5 s clips are not in retained
  runs, ComfyUI output, or trash (retention pruned them). Regenerating the pair
  is one benchmark arm per encoder, but the keep/remove call is a viewing
  judgment for the user.
- 2026-12-10 suite slow floor: raised 2.0 s to 4.0 s. The 2026-12-10 full suite
  named 13.2 s, 6.6 s, 3.6 s, 3.6 s, and 2.4 s classes, so a 2.0 s floor listed
  five names every run. At 4.0 s only the two structural outliers list.
- 2026-12-10 speech-to-speech recheck: no fit. The only true open-weight
  speech-to-speech family found is Sophon-Realtime (Apache-2.0, full-duplex):
  32B builds need one 80 GB GPU under vLLM-Omni, and the 4B Flash build still
  needs that serving stack with ROCm unverified. Everything else current is
  TTS or ASR, which the practice stack already covers separately.
- 2026-12-10 HRX GPU enumeration: blocker reconfirmed live. Installed
  `hrx-info` still reports `amdgpu: 0 devices` (task device only), the fix
  registry reports `llamacpp-hrx-api-port` drifted and two fixes needed, and
  the tensor probe `.cpp` was never tracked (the prebuilt runtime exe remains).
  The gap is the upstream HRX Windows runtime path, so a local rebuild cannot
  clear it until upstream Windows validation lands. TODO item stands.
- 2026-12-10 Qwen4 repo context + drafter (llama.cpp `qwen4-repo`, capacity
  131072 confirmed): long generation current (`draft-mtp,ngram-mod`) 80.6 tok/s
  at 0.94 acceptance against mtp-only 71.7 at 0.92 and legacy ngram 74.5.
  Ngram-heavy rewrite copy: current 80.7 tok/s against mtp-only 72.9. Repo arm
  is usable now that the 32768 step is gone, and the shipped drafter adds
  about 11-13% over MTP-only on both workloads. Rewrite grading failed in
  every arm because the model echoes reference files past the workload
  256-token cap instead of returning only the function, so decode stands
  but correctness does not. Strata 128K standing is the existing ladder
  (69.1 tok/s) in llamacpp TUNING.
- 2026-12-10 speech workspace unification: scoped, not built. The workspace has
  ASR and TTS arms only (speech.html fieldsets, PracticeRuntime llm/asr/tts
  services, chat starter injected by the llamacpp practice entry). An image arm
  needs a start callable injected beside start_chat, an image service in the
  runtime, an image fieldset under the same settings contract, and a wiring
  case beside audiocpp_comparison.cjs. First slice should be sd.cpp only, with
  the ComfyUI arm after it. TODO item stands at 4-6 h.
- 2026-12-10 suite input cache design: do not build. Hashing each class source
  plus its imported modules and skipping unchanged classes would save mainly
  full-suite runs (54 s measured), which the scoped selector plus push reuse
  already bound, while dynamic imports, fixture reads, ports, and environment
  stay invisible to the import graph and risk false green skips. Revisit only
  if a full suite passes about 3-4 minutes or the scoped selector misses a
  class in practice.
- 2026-12-10 Qwen4 bug-hunt screen: pass. Pi on Strata Qwen4 UD-IQ4_XS at
  131072 context repaired `staleness-large` in 58.2 s cold-process time,
  returncode 0, hidden check passed, modifying `scripts/shared/staleness.py`
  and its test in the sandbox copy. Commit `0bed90f7`.
