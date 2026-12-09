# Default local coding stack, 2026-12-09

The default for local agent repo work is Pi driving Strata on Unsloth's UD-IQ4_XS
Qwen4-35B-A3B pack, at the 128K repo-light context. Both engines read the one pack,
including its Q8_0 PLE shard, as [model memory](../../scripts/config/notes/MODEL-MEMORY.md)
records. This page is the curated public evidence for that default, decided in
[resolved questions](../OPEN-QUESTIONS-RESOLVED.md). Numbers elsewhere keep their
local-only artifacts, because builds and results keep changing and only this
decision needs a public record. Treat every number here as read on its stated date
for its stated build, not as a claim about later builds.

## Why this stack

1. **Pi is the harness.** It is the only coding client benchmarked by default, with
   the other harnesses wired but disabled, per the
   [coding agents guide](../../scripts/benchmarks/coding_agents/README.md) and
   [comparison vectors](../../scripts/benchmarks/COMPARISON-VECTORS.md). The
   2026-11-21 run below solved both tasks through Pi on each backend. Externally,
   Pi's author ran it on Terminal-Bench 2.0 against Codex, Cursor, and Windsurf
   with their native models in a leaderboard-eligible run, and reports the whole
   system prompt plus tool definitions at under 1000 tokens against roughly
   10,000-token native prompts elsewhere. Lightweight is the requirement with a
   local model, because every harness token is context spent before repo work
   starts, and the author notes heavier harnesses often struggle with
   self-hosted models' tool calling. [Zechner, 2025-11-30](https://mariozechner.at/posts/2025-11-30-pi-coding-agent/).
2. **IQ quants are faster on this card.** On RDNA3 the K-quant step at 32768 costs
   1.35x to 2.2x, and the same probe read IQ4_XS at 45.7 tok/s against Q4_K_XL at
   22.6 tok/s at 32K in llama.cpp. The full ladder is in the
   [Qwen4 long-context review](QWEN4-LONGCTX-2026-12-08.md), and the same-card
   published report there measures K-quants at about 3x the IQ cost.
3. **Strata is the faster engine on this pack.** At 128K the long-context review
   measured Strata decode at 69.1 tok/s against llama.cpp at 45.6 tok/s on the
   identical IQ4_XS pack, both serving the Q8 PLE from disk. Strata is therefore
   the default backend, with llama.cpp serving the same pack as fallback.
4. **Qwen4 is the latest local model that fits this PC.** The 36.2 GB pack runs on
   the 16 GB RX 7800 XT by mmap with the first 20 layers' experts on the CPU, as
   [model memory](../../scripts/config/notes/MODEL-MEMORY.md) records. No newer
   local model in the catalog supersedes it for repo work as of this date.

## Evidence

- [2026-11-21 coding comparison](DEFAULT-STACK-EVIDENCE-2026-11-21.md): Pi solved
  whitespace and ledger on the Strata and llama.cpp backends (2/2 each). The same
  run feeds the [coding engine ranking](../../scripts/benchmarks/CODING-ENGINE-RANKING.md),
  whose method and per-build caveats apply to every number in it.
- [Qwen4 long context, 2026-12-08](QWEN4-LONGCTX-2026-12-08.md): the quant ladder,
  the 32768 step, and the Strata context ladder to 768K.

Revisit this default when a newer local model fits the card, a K-quant pack closes
the RDNA3 gap, or a re-measure on current builds puts llama.cpp ahead on the same
pack. Until then the variable numbers stay in local run artifacts, and this page
stays the public record of why the stack is what it is.
