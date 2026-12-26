"""Target-specific framework asset patterns, deferred rows and executable facts for Windows 11."""

ASR = {
    "parakeet_vulkan": r"^parakeet-v.*-bin-win-vulkan-x64\.zip$",
    "parakeet_cpu": r"^parakeet-v.*-bin-win-cpu-x64\.zip$",
    "parakeet_stream_exe": "parakeet.dll",
    "parakeet_stream": r"^parakeet-v.*-lib-win-cpu-x64\.zip$",
    "nemo": r"^nemo-speech-(?!nightly-)[\d.]+-windows-x86_64-vulkan\.zip$",
    "speech": r"^speech-[\d.]+-windows-x64-vulkan\.zip$",
    "funasr": r"^funasr-llamacpp-windows-x64-vulkan\.zip$",
}

AUDIOCPP = {
    "in_use": True,
    "deferred_release": None,
    "deferred_espeak": None,
    "deferred_mecab": None,
    "vulkan_asset": r"audio-.*-bin-windows-x64-vulkan\.zip$",
    "rocm_asset": r"^audio-.*-bin-windows-x64-rocm[\d.]+-rocblas-test\.zip$",
    "espeak_asset": r"^espeak-ng\.msi$",
    "espeak_exe": "eSpeak NG/libespeak-ng.dll",
    "mecab_exe": "libmecab.dll",
}

LLAMACPP = {
    "vulkan": r"llama-.*-bin-win-vulkan-x64\.zip",
    "sccache": r"^sccache-v.*-x86_64-pc-windows-msvc\.zip$",
    "lemonade": r"llama-.*-windows-rocm-gfx110X-x64\.zip",
}

LOOM = {
    "sdk": r"^hrx_loom-\d[^-+]*-py3-none-win_amd64\.whl$",
    "serve": r"^loom-serve-.*-win_amd64\.zip$",
    "info": r"^amdf-info-.*-win_amd64\.zip$",
}

OTHER = {
    "jscpd": r"^jscpd-windows-x64-msvc\.tar\.gz$",
    "codecharta": r"^codecharta-visualization-win32-x64\.zip$",
    "omp_exe": "omp-windows-x64.exe",
    "omp_asset": r"^omp-windows-x64\.exe$",
    "goose_asset": r"^goose-x86_64-pc-windows-msvc\.zip$",
    "opencode_asset": r"^opencode-desktop-win-x64\.exe$",
    "opencode_in_use": True,
    "opencode_deferred": None,
    "codex_asset": r"^codex-x86_64-pc-windows-msvc\.exe$",
    "deepseek_feed": "https://download.deepseek.com/dsh-desk/feeds/win-x64",
    "deepseek_deferred": None,
    "gaiacpp": r"^gaiacpp-windows-x64\.zip$",
    "sd_rocm": r"sd-master-.*-bin-win-rocm-\d+\.\d+(?:\.\d+)?-x64\.zip",
    "sd_vulkan": r"^sd-master-.*-bin-win-vulkan-x64\.zip$",
    "kobold": r"koboldcpp-nocuda\.exe",
    "rustingstrata_asset": r"^rustingstrata-windows-x86_64\.exe$",
    "comfyui_in_use": True,
    "comfyui_deferred": None,
}

HRX_PREBUILT = False
