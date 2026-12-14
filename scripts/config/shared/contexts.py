"""Context sizes the screens share, so one default means one number everywhere.

`QUICK` is 32K, the code-test and first-check tier. The repo tiers are 128K, 256K and 512K, and
`REPO_WORK` is the one in use (`REPO_LIGHT`). `CHAT` and `PRACTICE` are both 16K as separate
variables, so Kobold chat and language practice can each move without the other.
`ASR_LITE` is 8K for the small ASR backends, whose turns are short audio, not chat context.
`BENCHMARK_SMALL` is 8K, the small fixed context a backend, stream or probe benchmark arm allocates.
Measured decode and prefill ladders live in the tuning guides.
A profile or a run may override the number, and the override is part of what the row records.

the whole-repo value in use, and the floor the bug-hunt benchmark needs

the steps a run can pick without editing a profile

Kobold chat and language practice: equal today, separate so either can move alone

small ASR backends (Qwen3-ASR, Gemma/Granite audio): short audio turns, not chat context

small fixed context for backend, context-stream and probe benchmark arms
"""

QUICK = 32768
REPO_LIGHT = 131072
REPO_MEDIUM = 262144
REPO_HEAVY = 524288
REPO_WORK = REPO_LIGHT
LADDER = (QUICK, REPO_LIGHT, REPO_MEDIUM, REPO_HEAVY)
CHAT = 16384
PRACTICE = 16384
ASR_LITE = 8192
BENCHMARK_SMALL = 8192
