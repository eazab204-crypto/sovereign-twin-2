"""The Phase 2 read tools, registered through the kernel's tool boundary.

Four tools, all read-only, all low risk, none of them approval-gated: listing a
directory, reading a file, reading a file's metadata, and searching. Each one
resolves its path through the workspace, refuses the sensitive names, and
carries the `untrusted_output` tag so the task that used it is tainted and any
later write or send is escalated.

A tool never resolves a path itself. If one did, the workspace would stop being
the single place the boundary lives.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from ..errors import PolicyDenied, SovereignError
from ..policy.registry import Risk, SideEffect, ToolRegistry, ToolSpec
from . import changes, commands, files, git as git_read, policy as command_policy, repomap
from . import tests as test_outcomes

FILE_LIST_SCHEMA = {
    "type": "object",
    "properties": {
        "path": {"type": "string", "minLength": 1},
        "limit": {"type": "integer", "minimum": 1, "maximum": 5000},
    },
    "additionalProperties": False,
}

FILE_READ_SCHEMA = {
    "type": "object",
    "properties": {
        "path": {"type": "string", "minLength": 1},
        "limit": {"type": "integer", "minimum": 1, "maximum": 64 * 1024 * 1024},
    },
    "required": ["path"],
    "additionalProperties": False,
}

FILE_META_SCHEMA = {
    "type": "object",
    "properties": {"path": {"type": "string", "minLength": 1}},
    "required": ["path"],
    "additionalProperties": False,
}

FILE_SEARCH_SCHEMA = {
    "type": "object",
    "properties": {
        "query": {"type": "string", "minLength": 1, "maxLength": 200},
        "path": {"type": "string", "minLength": 1},
        "mode": {"type": "string", "enum": ["content", "path"]},
        "glob": {"type": "string", "minLength": 1},
        "limit": {"type": "integer", "minimum": 1, "maximum": 500},
    },
    "required": ["query"],
    "additionalProperties": False,
}


FILE_WRITE_SCHEMA = {
    "type": "object",
    "properties": {
        "path": {"type": "string", "minLength": 1},
        "text": {"type": "string"},
        "base_sha256": {"type": "string", "minLength": 64, "maxLength": 64},
    },
    "required": ["path", "text"],
    "additionalProperties": False,
}

FILE_EDIT_SCHEMA = {
    "type": "object",
    "properties": {
        "path": {"type": "string", "minLength": 1},
        "operation": {"type": "string", "enum": ["replace", "insert"]},
        "old": {"type": "string"},
        "new": {"type": "string"},
        "line": {"type": "integer", "minimum": 1},
        "text": {"type": "string"},
        "base_sha256": {"type": "string", "minLength": 64, "maxLength": 64},
    },
    "required": ["path", "operation", "base_sha256"],
    "additionalProperties": False,
}

FILE_PATCH_SCHEMA = {
    "type": "object",
    "properties": {
        "path": {"type": "string", "minLength": 1},
        "patch": {"type": "string", "minLength": 1},
        "base_sha256": {"type": "string", "minLength": 64, "maxLength": 64},
    },
    "required": ["path", "patch", "base_sha256"],
    "additionalProperties": False,
}


def register_software_read_tools(registry: ToolRegistry, *, workspaces, tasks) -> None:
    """Register the four read tools. Call once, at the composition root."""

    def bound_workspace(ctx, *, tool: str):
        workspace_id = tasks.workspace_for_task(ctx.task_id)
        if workspace_id is None:
            raise PolicyDenied(
                "this task is not bound to a workspace; bind one before reading anything",
                tool=tool,
            )
        return workspaces.get(workspace_id)

    def target(ctx, args: dict, *, tool: str):
        workspace = bound_workspace(ctx, tool=tool)
        resolved = workspaces.resolve(workspace.workspace_id, args.get("path") or ".")
        root = Path(workspace.root)
        relative = resolved.relative_to(root).as_posix() or "."
        if files.is_sensitive(relative):
            raise PolicyDenied(
                f"{relative} is on the sensitive list; reading it needs the owner's approval",
                tool=tool,
                detail={"path": relative},
            )
        return workspace, resolved, relative

    # -- listing -----------------------------------------------------------
    def file_list(ctx, args: dict) -> dict:
        workspace, path, relative = target(ctx, args, tool="software.file_list")
        listed = files.list_dir(path, Path(workspace.root), limit=int(args.get("limit") or 500))
        return {
            "workspace_id": workspace.workspace_id,
            "absolute": str(path),
            **listed,
            "path": relative,
        }

    def verify_list(_ctx, _args, result: dict) -> dict:
        root = Path(result["absolute"])
        checks = [{"check": "directory_exists", "ok": root.is_dir()}]
        for entry in result.get("entries", [])[:5]:
            checks.append({"check": f"exists:{entry['path']}", "ok": (root / entry["name"]).exists()})
        return {"ok": all(c["ok"] for c in checks), "checks": checks}

    registry.register(ToolSpec(
        name="software.file_list",
        description="List one directory inside the task's workspace, with sizes, modes and whether git ignores each entry.",
        input_schema=FILE_LIST_SCHEMA,
        risk=Risk.LOW,
        side_effect=SideEffect.READ,
        handler=file_list,
        verifier=verify_list,
        tags=["software", "read", "untrusted_output"],
    ))

    # -- reading -----------------------------------------------------------
    def file_read(ctx, args: dict) -> dict:
        _workspace, path, relative = target(ctx, args, tool="software.file_read")
        limit = int(args.get("limit") or files.MAX_READ_BYTES)
        data = files.read_text(path, limit=limit)
        result = {"absolute": str(path), "path": relative, **data}
        if data["truncated"]:
            artifact = ctx.write_artifact(f"{path.name}.full", path.read_bytes(), "application/octet-stream")
            result["artifacts"] = [artifact.to_dict()]
            result["text"] = data["text"] + (
                f"\n[truncated at {data['read_bytes']} of {data['bytes']} bytes; "
                f"the whole file is artifact {artifact.artifact_id}]"
            )
        return result

    def verify_read(_ctx, _args, result: dict) -> dict:
        path = Path(result["absolute"])
        checks = [{"check": "exists", "ok": path.is_file()}]
        if path.is_file():
            checks.append({"check": "digest_matches", "ok": files.digest(path) == result["sha256"]})
            checks.append({"check": "size_matches", "ok": path.stat().st_size == result["bytes"]})
        for artifact in result.get("artifacts", []):
            checks.append({"check": "artifact_verifies",
                           "ok": bool(_ctx.artifact_store.verify(artifact["artifact_id"]).get("ok"))})
        return {"ok": all(c["ok"] for c in checks), "checks": checks}

    registry.register(ToolSpec(
        name="software.file_read",
        description="Read a text file inside the task's workspace: encoding, byte-order mark, line endings and SHA-256, refusing anything not valid UTF-8.",
        input_schema=FILE_READ_SCHEMA,
        risk=Risk.LOW,
        side_effect=SideEffect.READ,
        handler=file_read,
        verifier=verify_read,
        tags=["software", "read", "untrusted_output"],
    ))

    # -- metadata ----------------------------------------------------------
    def file_meta(ctx, args: dict) -> dict:
        _workspace, path, relative = target(ctx, args, tool="software.file_meta")
        return {"absolute": str(path), "path": relative, **files.meta(path)}

    def verify_meta(_ctx, _args, result: dict) -> dict:
        path = Path(result["absolute"])
        checks = [{"check": "exists", "ok": path.exists()}]
        if path.is_file():
            checks.append({"check": "digest_matches", "ok": files.digest(path) == result.get("sha256")})
        return {"ok": all(c["ok"] for c in checks), "checks": checks}

    registry.register(ToolSpec(
        name="software.file_meta",
        description="Report a path's size, modification time, SHA-256 and link flags inside the task's workspace, without returning its content.",
        input_schema=FILE_META_SCHEMA,
        risk=Risk.LOW,
        side_effect=SideEffect.READ,
        handler=file_meta,
        verifier=verify_meta,
        tags=["software", "read", "untrusted_output"],
    ))

    # -- searching ---------------------------------------------------------
    def file_search(ctx, args: dict) -> dict:
        workspace, path, relative = target(ctx, args, tool="software.file_search")
        root = Path(workspace.root)
        found = files.search(
            path,
            args["query"],
            mode=args.get("mode") or "content",
            glob=args.get("glob"),
            limit=int(args.get("limit") or 100),
        )
        found["hits"] = [
            {**hit, "path": (Path(relative) / hit["path"]).as_posix() if relative != "." else hit["path"]}
            for hit in found["hits"]
        ]
        return {"workspace_id": workspace.workspace_id, "absolute": str(path),
                "workspace_root": workspace.root, "query": args["query"], **found}

    def verify_search(_ctx, _args, result: dict) -> dict:
        root = Path(result["workspace_root"])
        checks = [{"check": "searched_path_exists", "ok": Path(result["absolute"]).exists()}]
        for hit in result.get("hits", [])[:5]:
            relative = hit["path"]
            if result["mode"] == "path":
                checks.append({"check": f"exists:{relative}", "ok": (root / relative).exists()})
                continue
            candidate = root / relative
            found = False
            if candidate.is_file():
                try:
                    lines = candidate.read_text(encoding="utf-8").splitlines()
                except (OSError, UnicodeDecodeError):
                    lines = []
                index = hit["line"] - 1
                found = 0 <= index < len(lines) and result["query"] in lines[index]
            checks.append({"check": f"hit:{relative}:{hit['line']}", "ok": found})
        return {"ok": all(c["ok"] for c in checks), "checks": checks}

    # -- the repository map ------------------------------------------------
    REPO_MAP_SCHEMA = {
        "type": "object",
        "properties": {
            "max_tokens": {"type": "integer", "minimum": 100, "maximum": 20000,
                           "description": "How large the map may be, in tokens."},
            "path": {"type": "string", "description": "A subdirectory of the workspace to map. Defaults to the whole workspace."},
        },
        "additionalProperties": False,
    }

    def repo_map(ctx, args: dict) -> dict:
        workspace = bound_workspace(ctx, tool="software.repo_map")
        root = Path(workspace.root).resolve()
        target_root = root
        if args.get("path"):
            target_root = (root / args["path"]).resolve()
            if root != target_root and root not in target_root.parents:
                raise PolicyDenied("the map is confined to the workspace", tool="software.repo_map")
        result = repomap.build(target_root, max_tokens=int(args.get("max_tokens") or 1000))
        return result

    def verify_repo_map(_ctx, args: dict, result: dict) -> dict:
        files = result.get("files") or []
        checks = [
            {"check": "map_not_empty", "ok": bool(result.get("map"))},
            {"check": "within_budget", "ok": result.get("tokens", 0) <= int(args.get("max_tokens") or 1000)},
            {"check": "names_its_files", "ok": bool(files) or result.get("fallback") == "tree"},
        ]
        return {"ok": all(check["ok"] for check in checks), "checks": checks}

    registry.register(ToolSpec(
        name="software.repo_map",
        description=(
            "Map the repository: the files the rest of the code refers to most, each with the "
            "definitions it holds, cut to a token budget. Falls back to a plain tree when no file "
            "has a language the map reads."
        ),
        input_schema=REPO_MAP_SCHEMA,
        risk=Risk.LOW,
        side_effect=SideEffect.READ,
        handler=repo_map,
        verifier=verify_repo_map,
        tags=["software", "read", "map"],
    ))

    registry.register(ToolSpec(
        name="software.file_search",
        description="Search file contents or file names inside the task's workspace, using ripgrep when it is installed.",
        input_schema=FILE_SEARCH_SCHEMA,
        risk=Risk.LOW,
        side_effect=SideEffect.READ,
        handler=file_search,
        verifier=verify_search,
        tags=["software", "read", "untrusted_output"],
    ))


def register_software_write_tools(registry: ToolRegistry, *, workspaces, tasks, ledger=None) -> None:
    """Register the three write tools. Call once, at the composition root.

    A successful write records the path in the task's change set, which is what
    the git write tools are allowed to stage later.
    """

    def target(ctx, args: dict, *, tool: str):
        workspace_id = tasks.workspace_for_task(ctx.task_id)
        if workspace_id is None:
            raise PolicyDenied(
                "this task is not bound to a workspace; bind one before writing anything",
                tool=tool,
            )
        workspace = workspaces.get(workspace_id)
        resolved = workspaces.resolve(workspace_id, args["path"])
        root = Path(workspace.root)
        relative = resolved.relative_to(root).as_posix()
        if relative.split("/")[0] == ".git":
            raise PolicyDenied(f"{relative} is inside .git; git's own files are not ours to edit", tool=tool)
        if files.is_sensitive(relative):
            raise PolicyDenied(
                f"{relative} is on the sensitive list; it is not writable through this tool",
                tool=tool,
                detail={"path": relative},
            )
        return workspace, resolved, relative

    def verify_written(_ctx, _args, result: dict) -> dict:
        path = Path(result["absolute"])
        checks = [{"check": "exists", "ok": path.is_file()}]
        if path.is_file():
            checks.append({"check": "digest_matches", "ok": files.digest(path) == result["after_sha256"]})
        return {"ok": all(c["ok"] for c in checks), "checks": checks}

    def file_write(ctx, args: dict) -> dict:
        _workspace, path, relative = target(ctx, args, tool="software.file_write")
        written = files.write_text(path, args["text"], base_sha256=args.get("base_sha256"))
        if ledger is not None:
            changes.record(ledger, task_id=ctx.task_id, path=relative, operation="write")
        return {"absolute": str(path), "path": relative, **written}

    registry.register(ToolSpec(
        name="software.file_write",
        description="Create a text file, or overwrite one that has not changed since it was read, inside the task's workspace.",
        input_schema=FILE_WRITE_SCHEMA,
        risk=Risk.LOW,
        side_effect=SideEffect.WRITE,
        handler=file_write,
        verifier=verify_written,
        tags=["software", "write"],
    ))

    def file_edit(ctx, args: dict) -> dict:
        _workspace, path, relative = target(ctx, args, tool="software.file_edit")
        operation = args["operation"]
        if operation == "replace":
            edited = files.str_replace(path, args.get("old", ""), args.get("new", ""),
                                       base_sha256=args.get("base_sha256"))
        else:
            edited = files.insert_lines(path, int(args.get("line", 0)), args.get("text", ""),
                                        base_sha256=args.get("base_sha256"))
        if ledger is not None:
            changes.record(ledger, task_id=ctx.task_id, path=relative, operation="edit")
        return {"absolute": str(path), "path": relative, **edited}

    registry.register(ToolSpec(
        name="software.file_edit",
        description="Replace exactly one occurrence of a string, or insert text at a line, in a file inside the task's workspace.",
        input_schema=FILE_EDIT_SCHEMA,
        risk=Risk.LOW,
        side_effect=SideEffect.WRITE,
        handler=file_edit,
        verifier=verify_written,
        tags=["software", "write"],
    ))

    def file_patch(ctx, args: dict) -> dict:
        _workspace, path, relative = target(ctx, args, tool="software.file_patch")
        applied = files.apply_patch(path, args["patch"], base_sha256=args.get("base_sha256"))
        if ledger is not None:
            changes.record(ledger, task_id=ctx.task_id, path=relative, operation="patch")
        return {"absolute": str(path), "path": relative, **applied}

    registry.register(ToolSpec(
        name="software.file_patch",
        description="Apply a unified diff to one file inside the task's workspace, refusing any hunk whose context does not match.",
        input_schema=FILE_PATCH_SCHEMA,
        risk=Risk.LOW,
        side_effect=SideEffect.WRITE,
        handler=file_patch,
        verifier=verify_written,
        tags=["software", "write"],
    ))


FILE_DELETE_SCHEMA = {
    "type": "object",
    "properties": {"path": {"type": "string", "minLength": 1}},
    "required": ["path"],
    "additionalProperties": False,
}

FILE_READ_SENSITIVE_SCHEMA = {
    "type": "object",
    "properties": {
        "path": {"type": "string", "minLength": 1},
        "limit": {"type": "integer", "minimum": 1, "maximum": 64 * 1024 * 1024},
    },
    "required": ["path"],
    "additionalProperties": False,
}


def register_software_destructive_tools(registry: ToolRegistry, *, workspaces, tasks, ledger=None) -> None:
    """Register the two tools that need a person. Both are high risk and approval-gated."""

    def bound(ctx, args: dict, *, tool: str, allow_sensitive: bool = False):
        workspace_id = tasks.workspace_for_task(ctx.task_id)
        if workspace_id is None:
            raise PolicyDenied("this task is not bound to a workspace; bind one first", tool=tool)
        workspace = workspaces.get(workspace_id)
        resolved = workspaces.resolve(workspace_id, args["path"])
        relative = resolved.relative_to(Path(workspace.root)).as_posix()
        if relative == ".":
            raise PolicyDenied("the workspace root itself is not a target", tool=tool)
        if relative.split("/")[0] == ".git":
            raise PolicyDenied(f"{relative} is inside .git; git's own files are not ours to delete or read", tool=tool)
        if not allow_sensitive and files.is_sensitive(relative):
            raise PolicyDenied(
                f"{relative} is on the sensitive list; it needs the owner's approval through software.file_read_sensitive",
                tool=tool,
            )
        return workspace, resolved, relative

    def file_delete(ctx, args: dict) -> dict:
        _workspace, path, relative = bound(ctx, args, tool="software.file_delete")
        removed = files.delete_file(path)
        if ledger is not None:
            changes.record(ledger, task_id=ctx.task_id, path=relative, operation="delete")
        return {"absolute": str(path), "path": relative, **removed}

    def verify_deleted(_ctx, _args, result: dict) -> dict:
        path = Path(result["absolute"])
        checks = [{"check": "gone", "ok": not path.exists()}]
        return {"ok": all(c["ok"] for c in checks), "checks": checks}

    registry.register(ToolSpec(
        name="software.file_delete",
        description="Delete one file, or an empty directory, inside the task's workspace. High risk, needs the owner's approval, and never deletes a tree.",
        input_schema=FILE_DELETE_SCHEMA,
        risk=Risk.HIGH,
        side_effect=SideEffect.IRREVERSIBLE,
        requires_approval=True,
        handler=file_delete,
        verifier=verify_deleted,
        tags=["software", "delete"],
    ))

    def file_read_sensitive(ctx, args: dict) -> dict:
        _workspace, path, relative = bound(ctx, args, tool="software.file_read_sensitive", allow_sensitive=True)
        if not files.is_sensitive(relative):
            raise PolicyDenied(
                f"{relative} is not on the sensitive list; read it with software.file_read",
                tool="software.file_read_sensitive",
            )
        limit = int(args.get("limit") or files.MAX_READ_BYTES)
        data = files.read_text(path, limit=limit)
        return {"absolute": str(path), "path": relative, **data}

    def verify_sensitive_read(_ctx, _args, result: dict) -> dict:
        path = Path(result["absolute"])
        checks = [{"check": "exists", "ok": path.is_file()}]
        if path.is_file():
            checks.append({"check": "digest_matches", "ok": files.digest(path) == result["sha256"]})
        return {"ok": all(c["ok"] for c in checks), "checks": checks}

    registry.register(ToolSpec(
        name="software.file_read_sensitive",
        description="Read a file whose name is on the sensitive list, such as .env or a key. High risk, needs the owner's approval, and returns the content as untrusted output.",
        input_schema=FILE_READ_SENSITIVE_SCHEMA,
        risk=Risk.HIGH,
        side_effect=SideEffect.READ,
        requires_approval=True,
        handler=file_read_sensitive,
        verifier=verify_sensitive_read,
        tags=["software", "read", "untrusted_output"],
    ))


COMMAND_RUN_SCHEMA = {
    "type": "object",
    "properties": {
        "argv": {"type": "array", "items": {"type": "string", "minLength": 1},
                 "minItems": 1, "maxItems": 64},
        "cwd": {"type": "string", "minLength": 1},
        "timeout_s": {"type": "number", "minimum": 1, "maximum": 600},
        "max_output_bytes": {"type": "integer", "minimum": 1024, "maximum": 4 * 1024 * 1024},
    },
    "required": ["argv"],
    "additionalProperties": False,
}


def register_software_command_tools(registry: ToolRegistry, *, workspaces, tasks) -> None:
    """Register software.command_run. The first tool that creates a process."""

    def command_run(ctx, args: dict) -> dict:
        workspace_id = tasks.workspace_for_task(ctx.task_id)
        if workspace_id is None:
            raise PolicyDenied("this task is not bound to a workspace; bind one first",
                               tool="software.command_run")
        workspace = workspaces.get(workspace_id)
        # Refused before a process exists, not after: an untrusted repository
        # cannot run code by being asked to.
        workspaces.require_code_execution(workspace_id, tool_name="software.command_run")
        cwd = workspaces.resolve(workspace_id, args.get("cwd") or ".")
        if not cwd.is_dir():
            raise commands.CommandRefused(f"{cwd} is not a directory")
        program = command_policy.resolve(args["argv"][0])
        argv = [str(program), *[str(part) for part in args["argv"][1:]]]
        command_class = command_policy.classify(program.name, argv[1:])
        result = commands.run(
            argv,
            cwd=cwd,
            timeout_s=float(args.get("timeout_s") or commands.DEFAULT_TIMEOUT_S),
            max_output_bytes=int(args.get("max_output_bytes") or commands.MAX_OUTPUT_BYTES),
            cancel_token=ctx.extras.get("cancel_event"),
        )
        stdout_artifact = ctx.write_artifact("command-stdout.txt", result["stdout"].encode("utf-8"), "text/plain")
        stderr_artifact = ctx.write_artifact("command-stderr.txt", result["stderr"].encode("utf-8"), "text/plain")
        return {
            "workspace_id": workspace_id,
            "program": str(program),
            "class": command_class,
            **result,
            "artifacts": [stdout_artifact.to_dict(), stderr_artifact.to_dict()],
        }

    def verify_command(ctx, _args, result: dict) -> dict:
        checks = [
            {"check": "exit_code_recorded", "ok": result.get("exit_code") is not None or result.get("timed_out")},
            {"check": "duration_recorded", "ok": float(result.get("duration_ms", 0)) > 0},
            {"check": "network_reported", "ok": result.get("network_used") in {"none", "possible", "unknown"}},
        ]
        if result.get("timed_out"):
            containment = result.get("containment", {})
            survivors = containment.get("survivors")
            # Unknown is not zero. A measurement that did not happen leaves the
            # question open, and an open question is not a pass.
            checks.append({"check": "no_survivors_after_timeout",
                           "ok": survivors == 0,
                           "detail": {"survivors": survivors,
                                      "state": containment.get("survivors_state"),
                                      "method": containment.get("survivors_method")}})
        for artifact in result.get("artifacts", []):
            checks.append({"check": "artifact_verifies",
                           "ok": bool(ctx.artifact_store.verify(artifact["artifact_id"]).get("ok"))})
        return {"ok": all(c["ok"] for c in checks), "checks": checks}

    registry.register(ToolSpec(
        name="software.command_run",
        description="Run one allowlisted program as an argument vector inside the task's workspace, with a deadline, an allowlisted environment, both streams captured and the whole process tree stopped on timeout.",
        input_schema=COMMAND_RUN_SCHEMA,
        risk=Risk.MEDIUM,
        side_effect=SideEffect.IRREVERSIBLE,
        handler=command_run,
        verifier=verify_command,
        tags=["software", "command", "untrusted_output"],
    ))


COMMAND_SHELL_SCHEMA = {
    "type": "object",
    "properties": {
        "command": {"type": "string", "minLength": 1, "maxLength": 2000},
        "cwd": {"type": "string", "minLength": 1},
        "timeout_s": {"type": "number", "minimum": 1, "maximum": 600},
    },
    "required": ["command"],
    "additionalProperties": False,
}


def register_software_shell_tool(registry: ToolRegistry, *, workspaces, tasks, enabled: bool = False) -> None:
    """Register software.command_shell, off unless the owner's settings turn it on.

    A shell is the widest tool there is: one string, any program, any argument.
    It stays refused by default, and even when it is enabled it is critical and
    approval-gated, so the owner sees the exact command before it runs.
    """

    def command_shell(ctx, args: dict) -> dict:
        if not enabled:
            raise PolicyDenied(
                "software.command_shell is off; a shell is enabled only by the owner's configuration",
                tool="software.command_shell",
            )
        workspace_id = tasks.workspace_for_task(ctx.task_id)
        if workspace_id is None:
            raise PolicyDenied("this task is not bound to a workspace", tool="software.command_shell")
        workspaces.require_code_execution(workspace_id, tool_name="software.command_shell")
        cwd = workspaces.resolve(workspace_id, args.get("cwd") or ".")
        shell = os.environ.get("COMSPEC") or "/bin/sh" if os.name == "nt" else "/bin/sh"
        result = commands.run(
            [shell, "-c" if os.name != "nt" else "/c", args["command"]],
            cwd=cwd,
            timeout_s=float(args.get("timeout_s") or commands.DEFAULT_TIMEOUT_S),
            cancel_token=ctx.extras.get("cancel_event"),
        )
        return {"workspace_id": workspace_id, "shell_enabled": enabled, **result}

    registry.register(ToolSpec(
        name="software.command_shell",
        description="Run one shell command string inside the task's workspace. Off by default, critical, and approval-gated when it is on.",
        input_schema=COMMAND_SHELL_SCHEMA,
        risk=Risk.CRITICAL,
        side_effect=SideEffect.IRREVERSIBLE,
        requires_approval=True,
        handler=command_shell,
        tags=["software", "command", "shell", "untrusted_output"],
    ))


GIT_STATUS_SCHEMA = {"type": "object", "properties": {}, "additionalProperties": False}
GIT_DIFF_SCHEMA = {
    "type": "object",
    "properties": {
        "staged": {"type": "boolean"},
        "commit": {"type": "string", "minLength": 1, "maxLength": 64},
        "paths": {"type": "array", "items": {"type": "string", "minLength": 1}, "maxItems": 20},
    },
    "additionalProperties": False,
}
GIT_LOG_SCHEMA = {
    "type": "object",
    "properties": {"limit": {"type": "integer", "minimum": 1, "maximum": 200}},
    "additionalProperties": False,
}
GIT_BRANCH_SCHEMA = {"type": "object", "properties": {}, "additionalProperties": False}


def register_software_git_read_tools(registry: ToolRegistry, *, workspaces, tasks) -> None:
    """The four git read tools. Nothing here writes to a repository."""

    def root_for(ctx, *, tool: str) -> Path:
        workspace_id = tasks.workspace_for_task(ctx.task_id)
        if workspace_id is None:
            raise PolicyDenied("this task is not bound to a workspace; bind one first", tool=tool)
        workspace = workspaces.get(workspace_id)
        if workspace.kind != "git":
            raise git_read.GitError(f"{workspace.root} is not a git repository")
        return Path(workspace.root)

    def git_status(ctx, _args: dict) -> dict:
        root = root_for(ctx, tool="software.git_status")
        return {"root": str(root), **git_read.status(root)}

    def git_diff(ctx, args: dict) -> dict:
        root = root_for(ctx, tool="software.git_diff")
        return {"root": str(root), **git_read.diff(root, staged=bool(args.get("staged")),
                                                   commit=args.get("commit"), paths=args.get("paths"))}

    def git_log(ctx, args: dict) -> dict:
        root = root_for(ctx, tool="software.git_log")
        return {"root": str(root), **git_read.log(root, limit=int(args.get("limit") or 20))}

    def git_branch(ctx, _args: dict) -> dict:
        root = root_for(ctx, tool="software.git_branch")
        return {"root": str(root), **git_read.branches(root)}

    def verify_git(_ctx, _args, result: dict) -> dict:
        root = Path(result["root"])
        checks = [{"check": "still_a_repository", "ok": (root / ".git").exists() or root.is_dir()}]
        if "head" in result:
            checks.append({"check": "head_matches_git",
                           "ok": result["head"] is None or result["head"] == git_read._git(root, "rev-parse", "HEAD").strip()})
        return {"ok": all(c["ok"] for c in checks), "checks": checks}

    for name, schema, handler, description in (
        ("software.git_status", GIT_STATUS_SCHEMA, git_status,
         "Report the working tree's state: branch, head, staged, unstaged and untracked paths."),
        ("software.git_diff", GIT_DIFF_SCHEMA, git_diff,
         "Return the unified diff of the working tree, the index, or one commit, optionally limited to paths."),
        ("software.git_log", GIT_LOG_SCHEMA, git_log,
         "Return recent commits with their sha, author, date, subject and files."),
        ("software.git_branch", GIT_BRANCH_SCHEMA, git_branch,
         "List the branches and name the current one with its head."),
    ):
        registry.register(ToolSpec(
            name=name,
            description=description,
            input_schema=schema,
            risk=Risk.LOW,
            side_effect=SideEffect.READ,
            handler=handler,
            verifier=verify_git,
            tags=["software", "git", "read", "untrusted_output"],
        ))


GIT_BRANCH_CREATE_SCHEMA = {
    "type": "object",
    "properties": {"name": {"type": "string", "minLength": 1, "maxLength": 120}},
    "required": ["name"],
    "additionalProperties": False,
}
GIT_SWITCH_SCHEMA = {
    "type": "object",
    "properties": {"name": {"type": "string", "minLength": 1, "maxLength": 120}},
    "required": ["name"],
    "additionalProperties": False,
}
GIT_STAGE_SCHEMA = {
    "type": "object",
    "properties": {"paths": {"type": "array", "items": {"type": "string", "minLength": 1},
                             "minItems": 1, "maxItems": 50}},
    "required": ["paths"],
    "additionalProperties": False,
}
GIT_COMMIT_SCHEMA = {
    "type": "object",
    "properties": {"message": {"type": "string", "minLength": 1, "maxLength": 4000}},
    "required": ["message"],
    "additionalProperties": False,
}


def register_software_git_write_tools(registry: ToolRegistry, *, workspaces, tasks, ledger) -> None:
    """Branch, stage and commit, restricted to the task's own change set."""

    def root_for(ctx, *, tool: str) -> tuple[str, Path]:
        workspace_id = tasks.workspace_for_task(ctx.task_id)
        if workspace_id is None:
            raise PolicyDenied("this task is not bound to a workspace; bind one first", tool=tool)
        workspace = workspaces.get(workspace_id)
        if workspace.kind != "git":
            raise git_read.GitError(f"{workspace.root} is not a git repository")
        return workspace_id, Path(workspace.root)

    def verify_git_write(_ctx, _args, result: dict) -> dict:
        root = Path(result["root"])
        checks = [{"check": "still_a_repository", "ok": root.is_dir()}]
        if result.get("sha"):
            checks.append({"check": "head_is_the_commit",
                           "ok": git_read._git(root, "rev-parse", "HEAD").strip() == result["sha"]})
        return {"ok": all(c["ok"] for c in checks), "checks": checks}

    def git_branch_create(ctx, args: dict) -> dict:
        _workspace_id, root = root_for(ctx, tool="software.git_branch_create")
        return {"root": str(root), **git_read.create_branch(root, args["name"])}

    def git_switch(ctx, args: dict) -> dict:
        _workspace_id, root = root_for(ctx, tool="software.git_switch")
        return {"root": str(root), **git_read.switch_branch(root, args["name"])}

    def git_stage(ctx, args: dict) -> dict:
        _workspace_id, root = root_for(ctx, tool="software.git_stage")
        paths = [str(path) for path in args["paths"]]
        for path in paths:
            # The owner's own dirty paths are not this task's to stage.
            changes.require_member(ledger, ctx.task_id, path)
            workspaces.resolve(_workspace_id, path)
        return {"root": str(root), **git_read.stage(root, paths)}

    def git_commit(ctx, args: dict) -> dict:
        _workspace_id, root = root_for(ctx, tool="software.git_commit")
        staged = git_read.staged_paths(root)
        own = set(changes.for_task(ledger, ctx.task_id))
        outside = [path for path in staged if path not in own]
        if outside:
            raise PolicyDenied(
                f"{outside} is staged but was not changed by this task; refusing to commit the owner's work",
                tool="software.git_commit",
                detail={"paths": outside},
            )
        return {"root": str(root), **git_read.commit(root, args["message"])}

    for name, schema, handler, description, effect in (
        ("software.git_branch_create", GIT_BRANCH_CREATE_SCHEMA, git_branch_create,
         "Create a local branch in the task's workspace.", SideEffect.WRITE),
        ("software.git_switch", GIT_SWITCH_SCHEMA, git_switch,
         "Switch to an existing branch, refused when the working tree has changes in the way.", SideEffect.WRITE),
        ("software.git_stage", GIT_STAGE_SCHEMA, git_stage,
         "Stage paths, and only paths this task changed.", SideEffect.WRITE),
        ("software.git_commit", GIT_COMMIT_SCHEMA, git_commit,
         "Commit the staged change set with a message, refusing to include anything this task did not change.",
         SideEffect.WRITE),
    ):
        registry.register(ToolSpec(
            name=name,
            description=description,
            input_schema=schema,
            risk=Risk.LOW,
            side_effect=effect,
            handler=handler,
            verifier=verify_git_write,
            tags=["software", "git", "write"],
        ))


TEST_RUN_SCHEMA = {
    "type": "object",
    "properties": {
        "argv": {"type": "array", "items": {"type": "string", "minLength": 1},
                 "minItems": 1, "maxItems": 32},
        "cwd": {"type": "string", "minLength": 1},
        "timeout_s": {"type": "number", "minimum": 1, "maximum": 3600},
    },
    "additionalProperties": False,
}


def register_software_test_tool(registry: ToolRegistry, *, workspaces, tasks) -> None:
    """Register software.test_run: a command whose result is a verdict, not a wall of text."""

    def test_run(ctx, args: dict) -> dict:
        workspace_id = tasks.workspace_for_task(ctx.task_id)
        if workspace_id is None:
            raise PolicyDenied("this task is not bound to a workspace; bind one first",
                               tool="software.test_run")
        workspaces.require_code_execution(workspace_id, tool_name="software.test_run")
        cwd = workspaces.resolve(workspace_id, args.get("cwd") or ".")
        program = command_policy.resolve(args["argv"][0])
        argv = [str(program), *[str(part) for part in args["argv"][1:]]]
        report_dir = Path(tempfile.mkdtemp(prefix="st-test-report-"))
        report_path = report_dir / "report.xml"
        is_pytest = "pytest" in " ".join(argv)
        run_argv = argv + ([f"--junitxml={report_path}"] if is_pytest and not any(
            part.startswith("--junitxml") for part in argv) else [])
        result = commands.run(run_argv, cwd=cwd,
                              timeout_s=float(args.get("timeout_s") or 900),
                              cancel_token=ctx.extras.get("cancel_event"))
        report = test_outcomes.parse_junit(report_path) if report_path.exists() else None
        verdict = test_outcomes.classify(
            exit_code=result["exit_code"], report=report, stdout=result["stdout"],
            stderr=result["stderr"], timed_out=result["timed_out"], cancelled=result["cancelled"],
        )
        artifacts = [
            ctx.write_artifact("test-stdout.txt", result["stdout"].encode("utf-8"), "text/plain").to_dict(),
            ctx.write_artifact("test-stderr.txt", result["stderr"].encode("utf-8"), "text/plain").to_dict(),
        ]
        if report_path.exists():
            artifacts.append(ctx.write_artifact("test-report.xml", report_path.read_bytes(),
                                                "application/xml").to_dict())
            report_path.unlink(missing_ok=True)
        try:
            report_dir.rmdir()
        except OSError:
            pass
        return {"workspace_id": workspace_id, "argv": run_argv, "exit_code": result["exit_code"],
                "stdout": result["stdout"], "stderr": result["stderr"],
                "duration_ms": result["duration_ms"], "timed_out": result["timed_out"],
                "cancelled": result["cancelled"], "verdict": verdict, "artifacts": artifacts,
                "network_used": result["network_used"]}

    def verify_test(_ctx, _args, result: dict) -> dict:
        verdict = result.get("verdict", {})
        checks = [
            {"check": "outcome_is_one_of_five", "ok": verdict.get("outcome") in test_outcomes.OUTCOMES},
            {"check": "pass_needs_zero_exit",
             "ok": not (verdict.get("outcome") == test_outcomes.PASS and result.get("exit_code") != 0)},
            {"check": "pass_needs_a_report",
             "ok": not (verdict.get("outcome") == test_outcomes.PASS and verdict.get("report") != "junit")},
        ]
        for artifact in result.get("artifacts", []):
            checks.append({"check": "artifact_verifies",
                           "ok": bool(_ctx.artifact_store.verify(artifact["artifact_id"]).get("ok"))})
        return {"ok": all(c["ok"] for c in checks), "checks": checks}

    registry.register(ToolSpec(
        name="software.test_run",
        description="Run a test command in the task's workspace and return one of PASS, FAIL, INCOMPLETE, SKIPPED or NOT RUN with the report hashed as an artifact.",
        input_schema=TEST_RUN_SCHEMA,
        risk=Risk.MEDIUM,
        side_effect=SideEffect.IRREVERSIBLE,
        handler=test_run,
        verifier=verify_test,
        tags=["software", "test", "untrusted_output"],
    ))


GIT_APPLY_SCHEMA = {
    "type": "object",
    "properties": {"patch": {"type": "string", "minLength": 1, "maxLength": 200000}},
    "required": ["patch"],
    "additionalProperties": False,
}


def register_software_git_apply_tool(registry: ToolRegistry, *, workspaces, tasks, ledger) -> None:
    """Register software.git_apply: a patch applied to the index, inside the change set."""

    def git_apply(ctx, args: dict) -> dict:
        workspace_id = tasks.workspace_for_task(ctx.task_id)
        if workspace_id is None:
            raise PolicyDenied("this task is not bound to a workspace; bind one first",
                               tool="software.git_apply")
        workspace = workspaces.get(workspace_id)
        if workspace.kind != "git":
            raise git_read.GitError(f"{workspace.root} is not a git repository")
        root = Path(workspace.root)
        paths = git_read.patch_paths(args["patch"])
        if not paths:
            raise git_read.GitError("the patch names no file")
        own = set(changes.for_task(ledger, ctx.task_id))
        dirty = set(git_read.status(root)["unstaged"] and
                    [entry["path"] for entry in git_read.status(root)["unstaged"]] or [])
        for path in paths:
            resolved = workspaces.resolve(workspace_id, path)
            relative = resolved.relative_to(root).as_posix()
            if relative.split("/")[0] == ".git":
                raise PolicyDenied(f"{relative} is inside .git; a patch does not edit git's own files",
                                   tool="software.git_apply")
            if files.is_sensitive(relative):
                raise PolicyDenied(f"{relative} is on the sensitive list", tool="software.git_apply")
            if relative in dirty and relative not in own:
                raise PolicyDenied(
                    f"{relative} has changes this task did not make; a patch would overwrite the owner's work",
                    tool="software.git_apply",
                )
        applied = git_read.apply_to_index(root, args["patch"])
        for path in applied["paths"]:
            changes.record(ledger, task_id=ctx.task_id, path=path, operation="git_apply")
        return {"root": str(root), **applied}

    def verify_apply(_ctx, _args, result: dict) -> dict:
        root = Path(result["root"])
        staged = git_read.staged_paths(root)
        checks = [{"check": f"staged:{path}", "ok": path in staged} for path in result["paths"]]
        return {"ok": all(c["ok"] for c in checks), "checks": checks}

    registry.register(ToolSpec(
        name="software.git_apply",
        description="Apply a unified diff to the working tree and the index of the task's repository, refusing a conflict, a path outside the workspace, or a file the owner has already changed.",
        input_schema=GIT_APPLY_SCHEMA,
        risk=Risk.MEDIUM,
        side_effect=SideEffect.WRITE,
        handler=git_apply,
        verifier=verify_apply,
        tags=["software", "git", "write"],
    ))
