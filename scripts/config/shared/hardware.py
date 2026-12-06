"""The adapters this machine has, so an engine can pin itself to the discrete one."""

# - adapter names, not paths: they are what the GPU backend reports, and a new host edits these two
DISCRETE_GPU = "AMD Radeon RX 7800 XT"
INTEGRATED_GPU = "AMD Radeon(TM) Graphics"


def read() -> dict[str, str]:
    """The tracked adapter names as a mapping, for a caller that wants both at once."""
    return {"discrete_gpu": DISCRETE_GPU, "integrated_gpu": INTEGRATED_GPU}


def discrete_gpu() -> str:
    """The adapter name every engine should select. The integrated one is never a substitute."""
    return DISCRETE_GPU
