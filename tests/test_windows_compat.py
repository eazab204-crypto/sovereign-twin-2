"""Windows-first compatibility, checked statically.

This file cannot prove the kernel runs on Windows from a Linux build box, and it
does not pretend to. What it can do is refuse the class of mistake that would
break on Windows: POSIX-only imports, fork, POSIX signals, absolute local paths,
and text files opened without an explicit encoding.
"""

from __future__ import annotations

import ast
import re
import sqlite3
from pathlib import Path

import pytest

SOURCE_ROOT = Path(__file__).resolve().parents[1] / "st"

FORBIDDEN_MODULES = {
    "fcntl",
    "termios",
    "pwd",
    "grp",
    "resource",
    "posix",
    "tty",
    "pty",
    "syslog",
    "crypt",
    "curses",
    "msvcrt",
    "winreg",
    "_winapi",
}

FORBIDDEN_CALLS = {"fork", "forkpty", "setsid", "getuid", "geteuid"}

NETWORK_MODULES = {"requests", "httpx", "aiohttp", "urllib3", "websockets"}

POSIX_PATH = re.compile(r"""["']/(home|tmp|usr|etc|var|opt|root|proc)/""")
WINDOWS_PATH = re.compile(r"""["'][A-Za-z]:\\""")
LOCAL_MACHINE_NAME = re.compile(r"DESKTOP-[A-Z0-9]+", re.IGNORECASE)


def python_files() -> list[Path]:
    return sorted(SOURCE_ROOT.rglob("*.py"))


def parsed() -> list[tuple[Path, ast.Module]]:
    return [(path, ast.parse(path.read_text(encoding="utf-8"))) for path in python_files()]


def test_no_posix_only_imports() -> None:
    offenders = []
    for path, tree in parsed():
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.split(".")[0] in FORBIDDEN_MODULES:
                        offenders.append((path.name, alias.name))
            elif isinstance(node, ast.ImportFrom) and node.module:
                if node.module.split(".")[0] in FORBIDDEN_MODULES:
                    offenders.append((path.name, node.module))
    assert not offenders, offenders


def test_no_fork_or_posix_only_calls() -> None:
    offenders = []
    for path, tree in parsed():
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and node.attr in FORBIDDEN_CALLS:
                offenders.append((path.name, node.attr))
            if isinstance(node, ast.Attribute) and node.attr == "SIGKILL":
                offenders.append((path.name, "signal.SIGKILL"))
    assert not offenders, offenders


def test_no_network_libraries() -> None:
    offenders = []
    for path, tree in parsed():
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.split(".")[0] in NETWORK_MODULES:
                        offenders.append((path.name, alias.name))
            elif isinstance(node, ast.ImportFrom) and node.module:
                if node.module.split(".")[0] in NETWORK_MODULES:
                    offenders.append((path.name, node.module))
    assert not offenders, offenders


def test_no_absolute_paths_or_machine_names() -> None:
    offenders = []
    for path in python_files():
        text = path.read_text(encoding="utf-8")
        for pattern in (POSIX_PATH, WINDOWS_PATH, LOCAL_MACHINE_NAME):
            if pattern.search(text):
                offenders.append((path.name, pattern.pattern))
    assert not offenders, offenders


def test_text_files_are_opened_with_an_encoding() -> None:
    offenders = []
    for path, tree in parsed():
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            is_open = isinstance(func, ast.Name) and func.id == "open"
            if isinstance(func, ast.Attribute) and func.attr == "open":
                # Path.open(...) and os.open(...) are file opens; Kernel.open() is a
                # class factory, not a file.
                receiver = func.value
                is_open = not (isinstance(receiver, ast.Name) and receiver.id[:1].isupper())
            if not is_open:
                continue
            mode = ""
            if len(node.args) > 1 and isinstance(node.args[1], ast.Constant):
                mode = str(node.args[1].value)
            for keyword in node.keywords:
                if keyword.arg == "mode" and isinstance(keyword.value, ast.Constant):
                    mode = str(keyword.value.value)
            binary = "b" in mode
            has_encoding = any(keyword.arg == "encoding" for keyword in node.keywords)
            if not binary and not has_encoding:
                offenders.append((path.name, node.lineno))
    assert not offenders, offenders


def test_package_imports_cleanly_and_needs_no_platform_shim() -> None:
    import st
    from st.runtime.kernel import Kernel

    assert st.__version__
    assert Kernel is not None


def test_zoneinfo_is_available() -> None:
    from zoneinfo import ZoneInfo

    assert ZoneInfo("Africa/Cairo") is not None


def test_sqlite_version_supports_wal_and_vacuum_into() -> None:
    assert sqlite3.sqlite_version_info >= (3, 27, 0), sqlite3.sqlite_version


def test_no_tab_indentation_or_crlf_line_endings() -> None:
    offenders = []
    for path in python_files():
        raw = path.read_bytes()
        if b"\r\n" in raw:
            offenders.append((path.name, "CRLF"))
        if b"\t" in raw:
            offenders.append((path.name, "tab"))
    assert not offenders, offenders
