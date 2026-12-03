# Coding engine ranking

Method: the coding-agent benchmark with Pi, the local `whitespace`, `duration` and `ledger` tasks, one repeat, 32K
context unless a row says otherwise. 27B arms sample at temperature 0; Inkling uses its own declared sampling.
Times include harness startup and tools. Each row is one engine and model pair, ranked by the median of its tasks.

## Swift-1.5 27B (IQ3_XXS, ISTA GSQ-RCO)

| Rank | Engine | Build | whitespace | ledger | Median |
| ---: | --- | --- | ---: | ---: | ---: |
| 1 | llama.cpp `vulkan` | b12602 418fe97b5 | 22.9 | 47.6 | **35.2** |
| 2 | llama.cpp `vulkan-1.0.0` | b12359 b1b770d90 | 22.3 | 51.4 | 36.9 |
| 3 | llama.cpp `rocm-lemonade` | b1383, llama.cpp 12600 29b52d398 | 21.0 | 76.1 | 48.6 |
| 4 | llama.cpp `unsloth` | b12588-mix c0c3de8 | 32.4 | 71.1 | 51.7 |
| 5 | Strata | control 0.1.60, engine 0.1.59 (64K) | 58.2 | 62.6 | 60.4 |

ROCm led prefill (501 and 502 tok/s) and decode (62.5 and 56.8), but its `ledger` run generated 37,435 tokens
against 24,459 for the rolling build, so its wall time is not a like-for-like rate comparison. The Strata row is
64K because its profile runs there; its older 32K pair read 74.1 and 144.0. Strata was then updated in its own app
to 0.2.18 with control and engine 0.1.64 on 2026-11-21 at 15:34, so the row above measures the 0.1.60 bundle until
the pair runs again.

## Flash Next (IQ2_XS, Strata weights)

1. Strata 0.1.60: 58.2 and 62.6, median 60.4 at 64K.
2. Avalon loads the same weights but only the micro pair exists: decode 27.6-34.1 against Strata's 22.9, prefill
   61-65 against 110.5, and TTFT 46-49 s against 27.4. No task-level row, ranked below Strata.

## Inkling-2-Mini (IQ3_XXS, Unsloth)

1. llama.cpp `vulkan` b12651: 32.1, 26.5 and 30.3, median 30.3 at 32K, every task passing; decode 43.0 and
   prefill 607 tok/s.
2. llama.cpp `unsloth` b12649-mix c7059d6 (retired): 28.3, 55.7 and 40.8, median 40.8; DSpark decoded
   54.1 tok/s at 80% acceptance, prefill 195.

Mainline b12602 loaded the `Mainline_Support` copy and answered nothing; b12651 runs it, so its row is new.

## Swift-tuned Inkling 2 Mini (2026-12-03)

Three arms on the same `inkling-q3.ini` at 32K, `vulkan` build 12969 (74e7f4465), one repeat per task:

| Arm | Weights | Startup | Cold prefill | Decode | TTFT |
| --- | --- | ---: | ---: | ---: | ---: |
| `inkling` | Unsloth IQ3_XXS, 11.66 GB | 12.8 s | 846 tok/s | 51.8 tok/s | 0.143 s |
| `inkling-swift-iq3s` | GSQ-RCO IQ3_S, 11.43 GB | 7.7 s | 959 tok/s | 54.0 tok/s | 0.143 s |
| `inkling-swift-mini` | Swift Mini IQ3_XXS, 13.31 GB | 7.6 s | 1002 tok/s | 53.0 tok/s | 0.137 s |

Speed separates them by at most 4 percent. The `chunk(text, limit)` answer does. The baseline packs
whitespace-separated words up to a character limit and hard-splits a word longer than the limit; IQ3_S reads
`limit` as a word count and returns nested lists; the Swift Mini packs characters but leaves an oversized
word over the limit. The baseline is the only answer that keeps the limit for every input. IQ3_S is fastest
because it answers without a visible reasoning pass, not because it codes better: 4.6 s against 12.2 s and
8.7 s.

## What to run

1. Default coding engine: llama.cpp `vulkan`, the rolling build. It wins the 27B median and supports the widest set
   of models.
2. Long context at 64K and beyond: the same build, since ROCm collapses above 64K.
3. Inkling 2 Mini: `vulkan` b12651, which runs the `Mainline_Support` copy on every task. The `unsloth` arm is
   retired, so decode-rate numbers above are history.
4. Flash Next: Strata; Avalon is the fallback if Strata fails.
5. The one engine fallback is the screened `vulkan-1.1.0`. `rocm-lemonade` stays selectable for a model that needs ROCm, not as a second fallback; both are within a few seconds of the rolling build at 32K.

## How to read "latest"

"Latest" means the build installed and measured at the stated date and time, not an open claim about upstream.
The 27B and Flash rows were read on 2026-11-21 at 15:26 (America/Regina): mainline b12602 (418fe97b5), Unsloth
b12588-mix-c0c3de8 (883286076), ROCm Lemonade b1383 (29b52d398), `vulkan-1.0.0` b12359 (b1b770d90), Strata
control 0.1.60. The Inkling pair is from 2026-11-23 at 10:52: mainline b12651 (f5e6915c2) and Unsloth b12649-mix
c7059d6 (189f431bf). Treat a number as reliable for that build and test the next one rather than assuming it
carries over. One repeat per task means a few seconds of noise, not a ranking gap.
