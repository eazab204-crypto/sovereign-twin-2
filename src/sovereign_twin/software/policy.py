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

# -- git, parsed rather than pattern-matched ---------------------------------
#
# Reading ``argv[1]`` as "the subcommand" is wrong: git accepts global options
# before the subcommand, so ``git -C <repo> push`` and
# ``git -c core.sshCommand=... push`` both reach push while argv[1] reads as an
# option. The parser below consumes the global options and their arguments the
# way git does, then classifies the subcommand it finds. Everything it cannot
# classify is refused: an unreadable command line is not a routine one.

#: git global options that take their value as the next argument.
GIT_GLOBAL_VALUE_OPTIONS = frozenset({
    "-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path",
    "--config-env", "--super-prefix", "--attr-source",
})

#: git global options that are complete on their own.
GIT_GLOBAL_FLAGS = frozenset({
    "-p", "--paginate", "-P", "--no-pager", "--bare", "--no-replace-objects",
    "--literal-pathspecs", "--glob-pathspecs", "--noglob-pathspecs",
    "--icase-pathspecs", "--no-optional-locks", "--no-advice",
    "--no-lazy-fetch", "--version", "-v", "--help", "-h",
})

#: Global options refused outright. Each one either points git at another
#: repository (escaping the workspace the command was confined to) or sets
#: arbitrary configuration, and git configuration names programs it will run -
#: ``core.pager``, ``core.sshCommand``, ``diff.external``, ``alias.*``,
#: ``core.hooksPath``. Reading a command line that carries one is not the same as
#: being able to bound what it does, so it is refused rather than escalated.
GIT_GLOBAL_DENIED = frozenset({
    "-c", "--config-env", "--git-dir", "--work-tree", "--namespace",
    "--exec-path", "--super-prefix", "--attr-source",
})

#: Subcommands that only read. Anything not named here is refused, so a git
#: subcommand nobody thought about fails closed instead of running unclassified.
GIT_READ_ONLY_SUBCOMMANDS = frozenset({
    "status", "diff", "log", "show", "rev-parse", "ls-files", "ls-tree", "blame",
    "describe", "cat-file", "shortlog", "show-ref", "for-each-ref", "merge-base",
    "name-rev", "rev-list", "whatchanged", "diff-tree", "diff-index", "diff-files",
    "check-ignore", "check-attr", "count-objects", "symbolic-ref", "var", "version",
    "help", "grep",
})

#: Subcommands with a read-only face and a writing one. The flags below are the
#: read-only face; anything else on the same command line is refused.
GIT_LISTING_SUBCOMMANDS = {
    "branch": {
        "flags": {"--list", "-l", "-a", "--all", "-r", "--remotes", "-v", "-vv",
                  "--verbose", "--show-current", "--contains", "--no-contains",
                  "--merged", "--no-merged", "--points-at", "--sort", "--format",
                  "--column", "--no-column", "-i", "--ignore-case", "--omit-empty"},
        "value_flags": {"--contains", "--no-contains", "--merged", "--no-merged",
                        "--points-at", "--sort", "--format"},
    },
    "tag": {
        "flags": {"--list", "-l", "-n", "--contains", "--no-contains", "--points-at",
                  "--sort", "--format", "-i", "--ignore-case", "--column",
                  "--no-column"},
        "value_flags": {"--contains", "--no-contains", "--points-at", "--sort", "--format", "-n"},
    },
}

#: Subcommands whose first word decides: these read, everything else writes.
GIT_FIRST_WORD_READ_ONLY = {
    "stash": {"list", "show"},
    "worktree": {"list"},
    "notes": {"list", "show"},
    "reflog": {"show"},
    "submodule": set(),
    "remote": set(),
}

#: Options that make an otherwise read-only subcommand run a program.
GIT_EXEC_OPTIONS = frozenset({"-O", "--open-files-in-pager", "--ext-diff", "--textconv"})

#: Subcommands named in the refusal as remote mutation, so the message says what
#: the operation would have done rather than only that it was refused.
GIT_REMOTE_SUBCOMMANDS = frozenset({"push", "remote", "submodule", "fetch", "pull"})


def _git_subcommand(argv: list[str]) -> tuple[str | None, list[str]]:
    """Split a git command line into its subcommand and that subcommand's argv.

    Global options are consumed the way git consumes them, including the
    attached forms (``-C<path>``, ``--git-dir=<path>``). A global option this
    parser does not know is refused: guessing what it means is how a bypass gets
    through. A command line with no subcommand at all (``git --version``) returns
    ``(None, [])`` and runs nothing that writes.
    """
    index = 1
    while index < len(argv):
        token = argv[index]
        if not token.startswith("-"):
            return token, argv[index + 1:]
        name = token.split("=", 1)[0]
        if name in GIT_GLOBAL_DENIED:
            raise PolicyDenied(
                f"git {name} is denied; it either points git at another repository or "
                "sets configuration that names programs git will run",
                tool="software.command_run",
                detail={"option": name},
            )
        if name in GIT_GLOBAL_VALUE_OPTIONS:
            if "=" in token or (len(token) > len(name) and name in {"-C", "-c"}):
                index += 1  # the value is attached to the option
                continue
            if index + 1 >= len(argv):
                raise PolicyDenied(
                    f"git {name} needs a value and the command line ends there; a command "
                    "line this parser cannot read is refused",
                    tool="software.command_run",
                )
            index += 2
            continue
        if token in GIT_GLOBAL_FLAGS:
            index += 1
            continue
        raise PolicyDenied(
            f"git {token} is not a global option this policy understands; an unreadable "
            "git command line is refused rather than guessed at",
            tool="software.command_run",
            detail={"option": token},
        )
    return None, []


def _git_read_only(subcommand: str, rest: list[str]) -> bool:
    """Whether this subcommand and its own arguments only read."""
    if subcommand in GIT_READ_ONLY_SUBCOMMANDS:
        return not any(part in GIT_EXEC_OPTIONS or part.startswith("-O") for part in rest)
    listing = GIT_LISTING_SUBCOMMANDS.get(subcommand)
    if listing is not None:
        index = 0
        while index < len(rest):
            part = rest[index]
            if part in listing["value_flags"]:
                index += 2
                continue
            if part in listing["flags"] or part.startswith("--sort=") or part.startswith("--format="):
                index += 1
                continue
            # A bare word is a branch or tag name, and naming one here means the
            # command is creating, moving or deleting it.
            return False
        return True
    first_words = GIT_FIRST_WORD_READ_ONLY.get(subcommand)
    if first_words is not None:
        return bool(rest) and rest[0] in first_words
    return False


def classify_git(argv: list[str]) -> str:
    """Refuse a git command line that writes, or say it is routine.

    The dedicated git tools (branch create, switch, stage, commit, apply) are the
    governed route for writes: they record what the task changed and the verifier
    checks it. Letting the same write through ``command_run`` would be a second,
    ungoverned route to the same effect, which is why a writing subcommand is
    refused here rather than escalated.
    """
    subcommand, rest = _git_subcommand(argv)
    if subcommand is None:
        return "routine"
    if subcommand in GIT_REMOTE_SUBCOMMANDS:
        raise PolicyDenied(
            f"git {subcommand} is denied; remote mutation is outside Phase 2",
            tool="software.command_run",
        )
    if _git_read_only(subcommand, rest):
        return "routine"
    raise PolicyDenied(
        f"git {subcommand} is denied; it writes, and writes belong to the governed git "
        "tools (git_branch_create, git_switch, git_stage, git_commit, git_apply)",
        tool="software.command_run",
        detail={"subcommand": subcommand},
    )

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
    if program == "git":
        return Finding(classify_git(argv) == "elevated", [])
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
