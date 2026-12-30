"""Which programs a command may name, and which arguments change the risk.

The allowlist bounds which programs exist for the tool at all. It does not bound
what a program does with its arguments: ``python -c`` is the python the owner
trusts, doing whatever the string says. That distinction is why the argument
classes below exist, and why WP-6 escalates them rather than pretending the
allowlist is enough.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

from ..errors import PolicyDenied

#: Programs the command tool may run. Absolute paths are resolved from PATH at
#: call time and the resolved path is recorded, so a shadowed binary is visible.
ALLOWLIST = frozenset({
    "python", "python3", "py", "pytest", "git", "node", "npm", "npx", "ruff", "mypy",
    "make", "go", "cargo", "dotnet", "java", "javac", "cmake", "ninja",
})

#: Programs refused outright. A development tool has no business fetching,
#: tunnelling or changing the machine's configuration.
DENIED = frozenset({
    "curl", "wget", "nc", "netcat", "ncat", "ssh", "scp", "sftp", "telnet", "ftp",
    "powershell", "pwsh", "cmd", "bash", "sh", "zsh", "fish", "csh",
    "reg", "regedit", "schtasks", "runas", "taskkill", "wmic",
    "rm", "del", "erase", "rmdir", "format", "mkfs", "dd", "shutdown", "reboot",
    "sudo", "su", "chmod", "chown", "icacls", "takeown",
})

#: Arguments that turn an ordinary program into an arbitrary-code runner.
CODE_ARGUMENTS = frozenset({"-c", "-e", "--eval", "--exec", "-m", "-Command", "-EncodedCommand"})

#: Subcommand pairs that reach the network or change the machine.
INSTALL_PAIRS = frozenset({("pip", "install"), ("pip3", "install"), ("npm", "install"),
                           ("npm", "ci"), ("npm", "i"), ("yarn", "add"), ("cargo", "install"),
                           ("go", "get"), ("dotnet", "add")})


def resolve(program: str) -> Path:
    """The absolute path of an allowed program, or a refusal naming why."""
    name = str(program).strip()
    if not name:
        raise PolicyDenied("a command needs a program", tool="software.command_run")
    base = Path(name).name.lower()
    if base.endswith(".exe"):
        base = base[:-4]
    if base in DENIED:
        raise PolicyDenied(f"{base} is on the denied list; it is not a development command", tool="software.command_run")
    if base not in ALLOWLIST:
        raise PolicyDenied(
            f"{base} is not on the allowlist; a command may only run an allowed program",
            tool="software.command_run",
            detail={"program": base},
        )
    found = shutil.which(name)
    if found is None:
        raise PolicyDenied(f"{base} is on the allowlist but was not found on PATH", tool="software.command_run")
    return Path(os.path.realpath(found))


def classify(program: str, arguments: list[str]) -> str:
    """'routine' or 'elevated'. Denied programs never reach this point."""
    base = Path(str(program)).name.lower()
    if base.endswith(".exe"):
        base = base[:-4]
    for argument in arguments:
        if argument in CODE_ARGUMENTS:
            return "elevated"
    if len(arguments) >= 2 and (base, arguments[0]) in INSTALL_PAIRS:
        return "elevated"
    if arguments and arguments[0] == "install":
        return "elevated"
    return "routine"
