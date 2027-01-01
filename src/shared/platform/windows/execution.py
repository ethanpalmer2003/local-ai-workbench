"""Windows process-token facts and sandbox policy reported beside execution context."""

import ctypes
from collections.abc import Mapping
from ctypes import wintypes

__all__ = ["execution_token", "execution_token_summary", "sandbox_refusal"]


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


def execution_token_summary(token: Mapping[str, bool] | None) -> tuple[str, bool]:
    """A readable note of the Windows token flags and whether they mean a blocking sandbox."""
    if token is None:
        return "AppContainer=unknown; administrator elevated=unknown", False
    app_container = token.get("app_container", False)
    elevated = token.get("administrator_elevated", False)
    return f"AppContainer={app_container}; administrator elevated={elevated}", bool(app_container)


def sandbox_refusal(application: str, token: Mapping[str, bool] | None) -> str:
    """The refusal when the Windows token says the host runs in an AppContainer sandbox."""
    if token and token.get("app_container"):
        return (
            f"{application} startup is unsupported in the Windows AppContainer sandbox for this workflow. "
            "Run in a normal terminal or through approved execution outside the sandbox."
        )
    return ""
