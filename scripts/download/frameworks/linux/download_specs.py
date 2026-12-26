"""Target-specific framework asset patterns, deferred rows and executable facts for Linux."""

ASR = {
    "parakeet_vulkan": r"^parakeet-v.*-bin-linux-vulkan-x64\.tar\.gz$",
    "parakeet_cpu": r"^parakeet-v.*-bin-linux-cpu-x64\.tar\.gz$",
    "parakeet_stream_exe": "libparakeet.so",
    "parakeet_stream": r"^parakeet-v.*-lib-linux-cpu-x64\.tar\.gz$",
    "nemo": r"^nemo-speech-(?!nightly-)[\d.]+-linux-x86_64-vulkan\.tar\.gz$",
    "speech": r"^speech-[\d.]+-linux-x64-vulkan\.zip$",
    "funasr": r"^funasr-llamacpp-linux-x64-vulkan\.tar\.gz$",
}

AUDIOCPP = {
    "in_use": False,
    "deferred_release": "upstream publishes Windows release assets only",
    "deferred_espeak": "the MSI unpack is Windows-only. Linux uses the system eSpeak NG package",
    "deferred_mecab": "portable provisioning reads the Windows wheel only",
    "vulkan_asset": r"audio-.*-bin-windows-x64-vulkan\.zip$",
    "rocm_asset": r"^audio-.*-bin-windows-x64-rocm[\d.]+-rocblas-test\.zip$",
    "espeak_asset": r"^espeak-ng\.msi$",
    "espeak_exe": "eSpeak NG/libespeak-ng.dll",
    "mecab_exe": "libmecab.dll",
}

LLAMACPP = {
    "vulkan": r"llama-.*-bin-ubuntu-vulkan-x64\.tar\.gz$",
    "sccache": r"^sccache-v.*-x86_64-unknown-linux-musl\.tar\.gz$",
    "lemonade": r"llama-.*-ubuntu-rocm-gfx110X-x64\.zip$",
}

LOOM = {
    "sdk": r"^hrx_loom-\d[^-+]*-py3-none-manylinux_2_39_x86_64\.whl$",
    "serve": r"^loom-serve-.*-manylinux_2_39_x86_64\.zip$",
    "info": r"^amdf-info-.*-manylinux_2_39_x86_64\.zip$",
}

OTHER = {
    "jscpd": r"^jscpd-linux-x64-gnu\.tar\.gz$",
    "codecharta": r"^codecharta-visualization-linux-x64\.zip$",
    "omp_exe": "omp-linux-x64",
    "omp_asset": r"^omp-linux-x64$",
    "goose_asset": r"^goose-x86_64-unknown-linux-gnu\.tar\.gz$",
    "opencode_asset": r"^opencode-desktop-linux-x86_64\.AppImage$",
    "opencode_in_use": False,
    "opencode_deferred": "the desktop installer is Windows-only in this catalog",
    "codex_asset": r"^codex-x86_64-unknown-linux-musl\.tar\.gz$",
    "deepseek_feed": "https://download.deepseek.com/dsh-desk/feeds/win-x64",
    "deepseek_deferred": "the desktop feed is Windows x64 only",
    "gaiacpp": r"^gaiacpp-linux-x64\.tar\.gz$",
    "sd_rocm": r"sd-master-.*-bin-Linux-Ubuntu-[\d.]+-x86_64-rocm-[\d.]+\.zip$",
    "sd_vulkan": r"^sd-master-.*-bin-Linux-Ubuntu-[\d.]+-x86_64-vulkan\.zip$",
    "kobold": r"^koboldcpp-linux-x64-nocuda$",
    "rustingstrata_asset": r"^rustingstrata-linux-x86_64$",
    "comfyui_in_use": False,
    "comfyui_deferred": "the vendor updater is a Windows batch script",
}

HRX_PREBUILT = True
