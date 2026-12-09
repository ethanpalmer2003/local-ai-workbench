"""Context sizes the screens share, so one default means one number everywhere.

`QUICK` is 32K for a first check. The repo tiers are 128K, 256K and 512K, and `REPO_WORK` is the
one in use (`REPO_LIGHT`). Measured decode and prefill ladders live in the tuning guides.
A profile or a run may override the number, and the override is part of what the row records.
"""

QUICK = 32768
REPO_LIGHT = 131072
REPO_MEDIUM = 262144
REPO_HEAVY = 524288
# the whole-repo value in use, and the floor the bug-hunt benchmark needs
REPO_WORK = REPO_LIGHT
# the steps a run can pick without editing a profile
LADDER = (QUICK, REPO_LIGHT, REPO_MEDIUM, REPO_HEAVY)
