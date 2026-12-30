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

from dataclasses import dataclass, field
from pathlib import Path as _Path

from ..errors import PolicyDenied
from ..policy.engine import Decision, PolicyEngine
from ..policy.registry import Risk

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
    # abspath, not realpath: resolving a virtual environment's python to the
    # base interpreter would drop the environment's site-packages.
    return Path(os.path.abspath(found))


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


#: Subcommands that reach a remote or change the machine. Denied, not escalated.
DENIED_SUBCOMMANDS = frozenset({
    ("git", "push"), ("git", "remote"), ("git", "submodule"), ("git", "config"),
    ("npm", "publish"), ("pip", "uninstall"), ("cargo", "publish"), ("dotnet", "publish"),
})

#: Programs whose mere presence in an argument is not suspicious: a path or a
#: message may mention them. Only the program being run decides the denial.
_DENIAL_IS_ABOUT_THE_PROGRAM = True


@dataclass(frozen=True)
class Finding:
    """What the argument inspection saw."""

    escalate: bool = False
    reasons: list[str] = field(default_factory=list)


def inspect_command(arguments: dict) -> Finding:
    """Look at one command_run call's argv. Denials raise; escalations are returned."""
    argv = [str(part) for part in (arguments.get("argv") or [])]
    if not argv:
        return Finding()
    program = _Path(argv[0]).name.lower()
    if program.endswith(".exe"):
        program = program[:-4]
    if program in DENIED:
        raise PolicyDenied(f"{program} is denied; the command tool does not fetch, tunnel or reconfigure",
                           tool="software.command_run")
    if len(argv) >= 2 and (program, argv[1]) in DENIED_SUBCOMMANDS:
        raise PolicyDenied(f"{program} {argv[1]} is denied; remote mutation is outside Phase 2",
                           tool="software.command_run")
    if program in {"pip", "pip3"} and len(argv) >= 2 and argv[1] == "install":
        return Finding(True, ["an install changes the environment and needs the owner"])
    if program in {"npm", "yarn"} and len(argv) >= 2 and argv[1] in {"install", "ci", "i", "add"}:
        return Finding(True, ["an install changes the environment and needs the owner"])
    for argument in argv[1:]:
        if argument in CODE_ARGUMENTS:
            return Finding(True, [f"{argument} runs code the allowlist cannot see inside"])
    return Finding()


class SoftwarePolicy(PolicyEngine):
    """The Phase 0 policy plus argument inspection for the command tool.

    A subclass, not a second engine: same registry, same approvals, same digest,
    same fail-closed behaviour when approvals are disabled. The only addition is
    that a command's argv is read before the decision is returned.
    """

    def evaluate(self, *, task, tool_name: str, arguments: dict) -> Decision:
        decision = super().evaluate(task=task, tool_name=tool_name, arguments=arguments)
        if tool_name not in {"software.command_run", "software.command_shell"}:
            return decision
        finding = inspect_command(arguments)
        if finding.escalate and decision.risk.rank < Risk.HIGH.rank:
            decision.risk = Risk.HIGH
            decision.requires_approval = True
            decision.reasons.extend(finding.reasons)
        return decision
