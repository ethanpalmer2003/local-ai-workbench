# Code review status

Index only: it lists what has been reviewed and links the record that holds the evidence.

Current shared-runtime, fixture and naming contracts pass non-live validation.
This is a scoped checkpoint, not an exhaustive codebase audit.

| Area | Current status |
| --- | --- |
| [Structure](STRUCTURE-REVIEW.md) | Canonical paths and concise-doc guards active |
| [Benchmarks](BENCHMARK-MIGRATION.md) | Shared lifecycle active. Coverage and comparable quality/resource measurements remain incomplete |
| [Runtime](RUNTIME-CONSOLIDATION.md) | Shared lifecycle, audio, uploads and native binding owners established |
| [Regressions](REGRESSION-FIXTURE-CONSOLIDATION.md) | Shared fixtures/contracts and explicit non-live/live boundary active |

Dated records, newest first: [embedding index research](EMBEDDING-INDEX-RESEARCH-2026-12-09.md),
[default local coding stack](GENERATED-DEFAULT-STACK.md) (generated from
[default_stack.yaml](../../scripts/config/shared/default_stack.yaml)),
[default stack evidence 2026-11-21](DEFAULT-STACK-EVIDENCE-2026-11-21.md),
[hipfire Windows](HIPFIRE-WINDOWS-2026-12-09.md),
[Qwen4 long context](QWEN4-LONGCTX-2026-12-08.md),
[Qwen4 PLE modes](QWEN4-PLE-2026-12-04.md), [Loom device evidence](LOOM-DEVICE-2026-12-03.md),
[self review pass 2](SELF-REVIEW-2026-11-22-PASS-2.md),
[self review](SELF-REVIEW-2026-11-22.md),
[heavyweight review triage](HEAVYWEIGHT-REVIEW-2026-11-21.md),
[ROCm driver timeout](ROCM-DRIVER-TIMEOUT-2026-11-13.md),
[embeddings](EMBEDDINGS-2026-11-10.md), [llama.cpp Vulkan](LLAMACPP-VULKAN-2026-11-09.md),
[ComfyUI video](COMFYUI-VIDEO-2026-11-09.md) and
[upstream Kokoro](UPSTREAM-KOKORO-2026-11-08.md).

Validation evidence belongs in [test status](../../scripts/tests/notes/STATUS-INDEX.md).
[TODO](../TODO.md) owns pending work. Procedures stay beside code. The
[review practice](../../.agents/CHECKS.md#review) owns review practice.
Keep these pages current-state only. Do not append migration narratives or old checks.
