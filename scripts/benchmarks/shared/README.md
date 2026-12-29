# Shared benchmark support

Every runner in this tree reads its measurement rules from here, so a result from one area means
the same thing as a result from another. Area runners stay in their own folder.

- `benchmark.py` covers the lifecycle (setup, load, warmup, measure, cleanup) and gates what counts
  as a completed sample `resident_http.py` is the HTTP client for a resident server.
- `reporting.py` writes the report shape `provenance.py` stamps the model, framework (commit and
  installed engine binaries) and producing-script state a run used.
- `timing.py`, `resources.py`, `paths.py`, `preflight.py` and `backends.py` are the leaves. They cover
  clocks, resource evidence, output paths, and refusal before a bad run. `resources.py` writes one
  `resources.json` with `vram` and `host` (CPU, RAM, SSD) sections. They also cover native benchmark
  backend sessions (reuse healthy services, start missing ones, stop only owned workers).
- Contracts: [benchmark guide](../README.md). Results: [MODEL-COMPARISONS](../MODEL-COMPARISONS.md). Caveats: [VRAM caveats](../../../.agents/templates/reports/VRAM-CAVEATS.md).
