"""Windows process-token facts reported beside execution context."""

import ctypes
from ctypes import wintypes

__all__ = ["execution_token"]


def execution_token() -> dict[str, bool] | None:
    """Read the current Windows process token flags, or None when unavailable."""
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    security = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    security.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    security.GetTokenInformation.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
    ]
    token = wintypes.HANDLE()
    if not security.OpenProcessToken(kernel.GetCurrentProcess(), 0x0008, ctypes.byref(token)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        flags: dict[str, bool] = {"app_container": False, "administrator_elevated": False}
        for name, info_class in (("app_container", 29), ("administrator_elevated", 20)):
            value = wintypes.DWORD()
            returned = wintypes.DWORD()
            if not security.GetTokenInformation(
                token, info_class, ctypes.byref(value), ctypes.sizeof(value), ctypes.byref(returned)
            ):
                raise ctypes.WinError(ctypes.get_last_error())
            flags[name] = bool(value.value)
        return flags
    finally:
        kernel.CloseHandle(token)
