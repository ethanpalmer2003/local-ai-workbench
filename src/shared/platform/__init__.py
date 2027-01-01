"""Operating-system boundaries for the two targets this repository supports.

Neutral modules import the facade in `api.py`. OS-specific path bindings, desktop hooks and
process helpers live under the matching `windows/` or `linux/` package and nowhere else.
"""
