# No-input TODO results

Concise outcomes from the no-input TODO batch, newest first. Durations are
wall-clock for the work described, not the TODO estimates.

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
- 2026-12-10 suite input cache design: do not build. Hashing each class source
  plus its imported modules and skipping unchanged classes would save mainly
  full-suite runs (54 s measured), which the scoped selector plus push reuse
  already bound, while dynamic imports, fixture reads, ports, and environment
  stay invisible to the import graph and risk false green skips. Revisit only
  if a full suite passes about 3-4 minutes or the scoped selector misses a
  class in practice.
