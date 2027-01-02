# VRAM caveats

- Sampled peaks are lower bounds. Polling adds overhead and can miss transients.
- Missing measurements are null, not zero.
- Baseline is recorded for context only, and no VRAM floor gates the run.
- Process values include descendants, and overlapping trees must not be added together.
- Windows process allocations can exceed physical dedicated-memory use. Linux reports dedicated per-device memory.
