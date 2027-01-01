"""Target-specific framework asset patterns, deferred rows and executable facts for Windows 11."""

from src.shared.platform import framework_releases

ASR = {**framework_releases.assets("ASR", "windows"), "parakeet_stream_exe": "parakeet.dll"}

AUDIOCPP = {
    **framework_releases.assets("AUDIOCPP", "windows"),
    "in_use": True,
    "additions_in_use": True,
    "deferred_release": None,
    "deferred_espeak": None,
    "deferred_mecab": None,
    "espeak_exe": "eSpeak NG/libespeak-ng.dll",
    "mecab_exe": "libmecab.dll",
}

LLAMACPP = framework_releases.assets("LLAMACPP", "windows")

LOOM = framework_releases.assets("LOOM", "windows")

OTHER = {
    **framework_releases.assets("OTHER", "windows"),
    "polystrata_exe": "bin/polystrata.cmd",
    "polystrata_lib_dir": "rocm/bin",
    "comfyui_in_use": True,
    "comfyui_deferred": None,
    "lemonade_in_use": True,
    "lemonade_deferred": None,
}

HRX_PREBUILT = False
