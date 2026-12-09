# Coding comparison

Copied unchanged from the 2026-11-21 benchmark_agents run artifacts. The run drove both backends with Pi on the whitespace and ledger tasks, one repeat each.

| Backend / model / harness | Solved / trials | Median task seconds | Median total tokens | Median TTFT | Median prefill tok/s | Median decode tok/s |
|---|---:|---:|---:|---:|---:|---:|
| strata / swift-1.5-iq2_xs-prefill / pi | 2/2 | 60.4 | 33,978 | 2.9 | 162 | 30.0 |
| llamacpp / Swift-1.5-Qwen3.8-27B-GSQ-RCO-IQ3_XXS-mtp / pi | 2/2 | 43.6 | 23,782 | 0.6 | 468 | 55.2 |

Task time includes harness startup, model calls and tools. Grading and backend startup are separate.
Tokens are server-reported API totals across all turns, including repeated input. Cached tokens are a subset of input.
TTFT, prefill and decode are medians of server-reported native timings per API request, so harness overhead is excluded.
Prefill counts only tokens the server actually prefilled, so prefix-cache reuse lowers it without lowering prompt tokens.
Missing usage is unavailable, not zero. Tokenizers, quants, chat templates and inference backends differ between models.
Only compare runs with the same tasks, repetitions, context, sampling and thinking limits.
