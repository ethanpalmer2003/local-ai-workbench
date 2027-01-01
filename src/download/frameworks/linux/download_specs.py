"""Target-specific framework asset patterns, deferred rows and executable facts for Linux."""

from src.shared.platform import framework_releases

ASR = {**framework_releases.assets("ASR", "linux"), "parakeet_stream_exe": "libparakeet.so"}

AUDIOCPP = {
    **framework_releases.assets("AUDIOCPP", "linux"),
    "in_use": True,
    "additions_in_use": False,
    "deferred_release": None,
    "deferred_espeak": "the MSI unpack is Windows-only. Linux uses the system eSpeak NG package",
    "deferred_mecab": "portable provisioning reads the Windows wheel only",
    "espeak_exe": "espeak-ng",
    "mecab_exe": "libmecab.so",
}

LLAMACPP = framework_releases.assets("LLAMACPP", "linux")

LOOM = framework_releases.assets("LOOM", "linux")

OTHER = {
    **framework_releases.assets("OTHER", "linux"),
    "polystrata_exe": "bin/polystrata",
    "polystrata_lib_dir": "rocm/lib",
    "comfyui_in_use": False,
    "comfyui_deferred": "the vendor updater is a Windows batch script",
    "lemonade_in_use": False,
    "lemonade_deferred": "the MSI unpack is Windows-only",
}

HRX_PREBUILT = True
