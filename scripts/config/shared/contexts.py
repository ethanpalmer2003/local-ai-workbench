"""Context sizes the screens share, so one default means one number everywhere.

`QUICK` is 32K for a first check. The repo tiers are 128K, 256K and 512K, and `REPO_WORK` is the
one in use (`REPO_LIGHT`). Measured decode and prefill: 32K llama.cpp 45.7/60.6 and Strata
70.4/537, 128K 45.6/57.6 and 69.1/537, 256K 36.2/47.9 at `--n-cpu-moe 28` and 71.2/336, 512K
Strata 64.5/303. A profile or a run may override the number, and the override is part of what
the row records.
"""

QUICK = 32768
REPO_LIGHT = 131072
REPO_MEDIUM = 262144
REPO_HEAVY = 524288
# - the whole-repo value in use, and the floor the bug-hunt benchmark needs
REPO_WORK = REPO_LIGHT
# - the steps a run can pick without editing a profile
LADDER = (QUICK, REPO_LIGHT, REPO_MEDIUM, REPO_HEAVY)
