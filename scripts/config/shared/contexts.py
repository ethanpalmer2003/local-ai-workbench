"""Context sizes the screens share, so one default means one number everywhere.

Quick checks start at 32K; a meaningful comparison runs at 64K; 96K is the deep arm when the model and
card still fit. A profile or a run may override the number, and the override is part of what the row records.
"""

QUICK = 32768
MEANINGFUL = 65536
DEEP = 98304
# - the ladder a quick screen can walk without editing a profile
LADDER = (QUICK, MEANINGFUL, DEEP)
