"""The OS-specific patterns the platform audit detects outside the platform areas."""

import re

MARKERS = (
    (
        "platform-branch",
        re.compile(
            r"\bsys\.platform\b|\bos\.name\b|\bplatform\.system\s*\(|\bIS_WINDOWS\b|"
            r"\bEXE_SUFFIX\b|\bVENV_BIN_NAME\b|\bHSA_RUNTIME_NAME\b|\bprocess\.platform\b"
        ),
    ),
    (
        "windows-specific",
        re.compile(
            r"\bwin32\b|\bWinDLL\b|\bwintypes\b|\bkernel32\b|\badvapi32\b|\bWinError\b|"
            r"\bstartfile\b|\bCREATE_NEW_CONSOLE\b|\bCREATE_NO_WINDOW\b|\btaskkill\b|"
            r"\bwhere\.exe\b|\bvswhere(?:\.exe)?\b|\bcmd\.exe\b|\bpowershell(?:\.exe)?\b|"
            r"\bpwsh\b|\bAppContainer\b|\bMSVC(?:_ROOT|_VERSION)?\b|\bWINDOWS_KITS_ROOT\b|"
            r"\bWINDOWS_SDK_VERSION\b|\bVSWHERE_EXE\b|\bRC_EXE\b|\bvcvarsall\b|"
            r"\bWindows Kits\b|\bLow integrity\b|\blow-integrity\b|\bmklink\b|"
            r"\bProgram Files\b|\bWINDOWS_DATA_DIR\b|\bSystemRoot\b|\bUSERPROFILE\b"
        ),
    ),
    (
        "linux-specific",
        re.compile(
            r"/opt/rocm|libc\.so\.6|\bLD_LIBRARY_PATH\b|hsa-runtime64\.so|libparakeet\.so|"
            r"\bmanylinux\b|\blinux-x64\b|\blinux_amd64\b|/dev/kfd|/usr/lib"
        ),
    ),
)
