"""Context sizes the screens share, so one default means one number everywhere.

Quick checks start at 32K. A meaningful comparison runs at 64K. 96K is the deep arm when the model and
card still fit. Whole-repo edits use `REPO_WORK`, the 64K floor for work that reads more than a toy file.
A profile or a run may override the number, and the override is part of what the row records.
"""

QUICK = 32768
MEANINGFUL = 65536
# - the floor for whole-repo work and the bug-hunt benchmark. A quick screen stays at QUICK
REPO_WORK = 65536
DEEP = 98304
# - the ladder a quick screen can walk without editing a profile
LADDER = (QUICK, MEANINGFUL, DEEP)
