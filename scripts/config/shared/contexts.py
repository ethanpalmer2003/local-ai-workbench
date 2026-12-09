"""Context sizes the screens share, so one default means one number everywhere.

`QUICK` is 32K and every profile's default: llama.cpp 45.7 tok/s decode and 60.6 prefill, Strata
70.4 and 537. `WORK` is 256K for long runs: Strata 71.2 and 336, llama.cpp 36.2 and 47.9 at
`--n-cpu-moe 28`. `REPO_WORK` is the whole-repo floor and equals `WORK`. A profile or a run may
override the number, and the override is part of what the row records.
"""

QUICK = 32768
WORK = 262144
# - the floor for whole-repo work and the bug-hunt benchmark, at the long-run value
REPO_WORK = WORK
# - the two steps a run can pick without editing a profile
LADDER = (QUICK, WORK)
