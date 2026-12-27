"""Process integrity levels: is this target above us?

The design forbids an elevated host and has no path to elevation. What it did not
have, until this module, was any way to tell whether a *target* sits above the
host: the refusal came from the operating system at the moment of input, which is
a real refusal but arrives as an access-denied from pywinauto rather than as a
statement the runtime can act on and report.

This module reads the mandatory integrity level out of a process token. It is
read-only: it opens a handle, asks for ``TokenIntegrityLevel``, and closes. It
never changes a token, never elevates, and never attempts an operation to see what
happens.

Levels, in Windows' own vocabulary: ``medium`` is an ordinary user, ``high`` is an
elevated process, ``system`` is LocalSystem. ``unknown`` means the token could not
be read, which is not evidence of elevation and is treated as such.
"""

from __future__ import annotations

import sys

#: The integrity RIDs Windows uses, and the names this project uses for them.
_LEVELS = {
    0x0000: "untrusted",
    0x1000: "low",
    0x2000: "medium",
    0x3000: "high",
    0x4000: "system",
}

#: Levels at or above this one are elevated relative to an ordinary user.
ELEVATED = frozenset({"high", "system"})


def available() -> bool:
    """Whether this platform can answer the question at all."""
    return sys.platform == "win32"


def level_for_pid(pid: int) -> str:
    """The integrity level of a process, or ``"unknown"``.

    Never raises: a probe that cannot read a token says so, and the caller decides
    what that means. On a non-Windows platform the answer is ``"unknown"``.
    """
    if not available() or not pid:
        return "unknown"
    try:
        import ctypes
        from ctypes import wintypes

        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        TOKEN_QUERY = 0x0008
        TokenIntegrityLevel = 25

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)

        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        advapi32.OpenProcessToken.restype = wintypes.BOOL
        advapi32.OpenProcessToken.argtypes = (wintypes.HANDLE, wintypes.DWORD,
                                              ctypes.POINTER(wintypes.HANDLE))
        advapi32.GetTokenInformation.restype = wintypes.BOOL
        advapi32.GetTokenInformation.argtypes = (wintypes.HANDLE, ctypes.c_int,
                                                 ctypes.c_void_p, wintypes.DWORD,
                                                 ctypes.POINTER(wintypes.DWORD))

        process = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
        if not process:
            return "unknown"
        token = wintypes.HANDLE()
        try:
            if not advapi32.OpenProcessToken(process, TOKEN_QUERY, ctypes.byref(token)):
                return "unknown"
            size = wintypes.DWORD(0)
            advapi32.GetTokenInformation(token, TokenIntegrityLevel, None, 0,
                                         ctypes.byref(size))
            if not size.value:
                return "unknown"
            buffer = ctypes.create_string_buffer(size.value)
            if not advapi32.GetTokenInformation(token, TokenIntegrityLevel, buffer,
                                                size.value, ctypes.byref(size)):
                return "unknown"
            # TOKEN_MANDATORY_LABEL is a SID_AND_ATTRIBUTES whose first field is the
            # SID pointer; the RID is the last sub-authority of that SID.
            sid_pointer = ctypes.cast(buffer, ctypes.POINTER(ctypes.c_void_p))[0]
            if not sid_pointer:
                return "unknown"
            advapi32.GetSidSubAuthorityCount.restype = ctypes.POINTER(ctypes.c_ubyte)
            advapi32.GetSidSubAuthorityCount.argtypes = (ctypes.c_void_p,)
            count = advapi32.GetSidSubAuthorityCount(sid_pointer)[0]
            advapi32.GetSidSubAuthority.restype = ctypes.POINTER(wintypes.DWORD)
            advapi32.GetSidSubAuthority.argtypes = (ctypes.c_void_p, wintypes.DWORD)
            rid = advapi32.GetSidSubAuthority(sid_pointer, count - 1)[0]
            return _LEVELS.get(int(rid), f"0x{int(rid):x}")
        finally:
            if token:
                kernel32.CloseHandle(token)
            kernel32.CloseHandle(process)
    except Exception:
        return "unknown"


def own_level() -> str:
    """The integrity level of this process."""
    import os

    return level_for_pid(os.getpid())


def is_elevated(level: str) -> bool:
    return level in ELEVATED


def posture_warning(level: str) -> str | None:
    """The sentence to print when a run was collected from a host that cannot prove
    the boundary. ``None`` when the level is ordinary and nothing needs saying.

    An elevated host is not a safer host here: it is a host with no target above
    it, so the refusal this project claims can never be exercised from one.
    """
    if not is_elevated(level):
        return None
    return (
        f"This host is at {level!r} integrity, and the design forbids an elevated "
        "host: no target sits above it, so this run cannot establish the integrity "
        "boundary and cannot be offered as owner-machine (E3) evidence. Run the "
        "suite from a non-elevated session on a machine with UAC enabled."
    )


def target_is_above_us(target_level: str, host_level: str) -> bool:
    """Whether acting on a process at ``target_level`` would cross a boundary.

    An elevated target is above an ordinary host. An elevated host is above an
    ordinary target, and that is the case the design forbids outright, so it is
    reported separately rather than treated as permission.
    """
    return is_elevated(target_level) and not is_elevated(host_level)
