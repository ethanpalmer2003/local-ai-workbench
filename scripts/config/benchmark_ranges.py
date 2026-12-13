"""Expected ranges for measured benchmark metrics, compared at report time.

A range is a gross-regression tripwire, not a performance target: wide enough that machine load
never trips it, narrow enough that a CPU fallback or a wrong-backend run does. A measured value
outside its range prints as a finding beside the results (see
`scripts.benchmarks.shared.reporting.print_range_findings`). The run's artifacts keep the exact
numbers either way. Seed each range from a cited measured run, never from a guess.
"""

# Strata profile screen decode medians: Swift GSQ IQ3_S 114.4 tok/s and UD-IQ4_XS 96.4 tok/s
# (runs 1797097205537388500 and 1797097433082220900, 2026-12-12). A CPU fallback decodes at
# single-digit tok/s, far below the floor.
STRATA_DECODE_TOK_S = (40.0, 300.0)
