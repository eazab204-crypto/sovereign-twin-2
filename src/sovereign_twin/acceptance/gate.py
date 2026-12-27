"""Release gate: explicit statuses, explicit requirements, honest aggregate.

Four statuses, and the difference between them is the point:

    PASS       the capability ran here and succeeded, with evidence
    FAIL       it ran here and failed
    INCOMPLETE it should have been verified here and was not
    SKIPPED    deliberately not verified here, with a stated reason and a
               named job that is responsible for it instead

A capability is `required` or optional. The gate accepts a release only when
every required capability is PASS in at least one job's evidence, and no job
reported FAIL for it. Optional capabilities never block; they are still
reported, because "not verified" and "verified absent" are different facts.

Optional is not the same as unenforced. A capability the release actually targets
is required for that release, through ``targeted``: a Windows release that enables
the Windows Host Agent must not be accepted without host evidence, and a release
that does not target it must not be blocked by its absence. That is the difference
between "we did not verify it here" and "we shipped without it".

This module is deliberately free of I/O so it can be unit-tested directly and
so the same rules apply in CI and on a laptop.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path


class Status(str, Enum):
    PASS = "PASS"
    FAIL = "FAIL"
    INCOMPLETE = "INCOMPLETE"
    SKIPPED = "SKIPPED"


_RANK = {Status.FAIL: 0, Status.INCOMPLETE: 1, Status.SKIPPED: 2, Status.PASS: 3}


@dataclass(frozen=True)
class CapabilitySpec:
    name: str
    required: bool
    group: str          # core | platform | integrated | optional
    description: str


CORE = "core"
PLATFORM = "platform"
INTEGRATED = "integrated"
OPTIONAL = "optional"

SPECS: dict[str, CapabilitySpec] = {
    spec.name: spec
    for spec in [
        CapabilitySpec("single_runtime", True, CORE, "one composition root and one execution path"),
        CapabilitySpec("langgraph_orchestration", True, CORE, "LangGraph plans, interrupts and resumes"),
        CapabilitySpec("mcp_gateway", True, CORE, "MCP discovery and invocation through the gateway"),
        CapabilitySpec("model_gateway", True, CORE, "the provider gateway answers through a real provider"),
        CapabilitySpec("playwright", True, CORE, "a real browser reads a real page"),
        CapabilitySpec("persistence_recovery", True, CORE, "checkpoint resume and crash reconciliation"),
        CapabilitySpec("approval_and_default_deny", True, CORE, "a high-risk action pauses for the owner"),
        CapabilitySpec("audit_and_receipts", True, CORE, "ledger and receipts verify"),
        CapabilitySpec("end_to_end", True, CORE, "the unified scenario finishes and verifies"),
        CapabilitySpec("windows_compatibility", True, PLATFORM, "the suite and scenario run on Windows"),
        # Phase 1 host capability. Optional until the native suite is stable, as
        # the Phase 1 plan requires; the host job's own step already refuses a run
        # where the native tests did not execute.
        CapabilitySpec("windows_host_agent", False, PLATFORM, "the host tools run against a real Windows desktop"),
        CapabilitySpec("openhands", True, INTEGRATED, "OpenHands executes a bounded task"),
        CapabilitySpec("ollama_inference", True, INTEGRATED, "Ollama completes an inference request"),
        CapabilitySpec("cloud_provider", False, OPTIONAL, "a free-tier cloud model answers"),
        CapabilitySpec("isolated_openhands_mode", False, OPTIONAL, "OpenHands runs in a container"),
    ]
}

REQUIRED = tuple(name for name, spec in SPECS.items() if spec.required)

#: The Phase 1 host capability. Optional by default, required once a release
#: targets it, which is the policy the Phase 1 closure brief asks for.
HOST_CAPABILITY = "windows_host_agent"


def targeted_capabilities(*, host_agent_enabled: bool = False) -> tuple[str, ...]:
    """The optional capabilities this release targets, and so must prove.

    A release that enables the Windows Host Agent targets it. A release that does
    not enable it targets nothing extra, and stays unblocked by its absence.
    """
    return (HOST_CAPABILITY,) if host_agent_enabled else ()


def _is_evidence(entry: dict) -> bool:
    """Whether a PASS is backed by tests that actually ran.

    The host report carries counts, and a PASS with zero executed tests, or with
    failures in the counts behind it, is not evidence. Reports without counts are
    judged on their status alone, which is how every other capability is judged.
    """
    if entry.get("status") != Status.PASS.value:
        return False
    counts = entry.get("counts")
    if not counts:
        return True
    return (int(counts.get("executed") or 0) > 0
            and int(counts.get("failures") or 0) == 0
            and int(counts.get("errors") or 0) == 0)


@dataclass
class Capability:
    name: str
    status: Status
    detail: str
    job: str
    evidence: str = ""
    required: bool = True
    group: str = CORE

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "status": self.status.value,
            "detail": self.detail,
            "job": self.job,
            "evidence": self.evidence,
            "required": self.required,
            "group": self.group,
        }


def _cap(name: str, status: Status, detail: str, job: str, evidence: str = "") -> Capability:
    spec = SPECS[name]
    return Capability(name=name, status=status, detail=detail, job=job, evidence=evidence,
                      required=spec.required, group=spec.group)


def evaluate_observations(obs: dict) -> list[Capability]:
    """Turn one job's raw observations into explicit capability statuses."""
    job = obs.get("job", "unified")
    platform = str(obs.get("platform", ""))
    executed = obs.get("executed") or []
    tools = {step.get("tool") for step in executed}
    verified = all(bool(step.get("verified")) for step in executed) if executed else False
    caps: list[Capability] = []

    caps.append(_cap("single_runtime", Status.PASS if obs.get("runtime_built") else Status.FAIL,
                     "one composition root built every service" if obs.get("runtime_built")
                     else "the runtime did not build", job, "app.build_runtime"))

    interrupted = bool(obs.get("interrupted"))
    resumed = obs.get("resumed_status")
    caps.append(_cap("langgraph_orchestration",
                     Status.PASS if interrupted and resumed == "done" else Status.FAIL,
                     f"interrupted={interrupted}, resumed status={resumed}",
                     job, "workflow interrupt + resume in a separate process"))

    mcp_ready = bool(obs.get("mcp_ready"))
    mcp_used = any(str(t).startswith("mcp.") for t in tools)
    caps.append(_cap("mcp_gateway", Status.PASS if (mcp_ready and mcp_used) else Status.FAIL,
                     f"server ready={mcp_ready}, tool invoked={mcp_used}", job, "mcp.server_registered + tool.called"))

    answered = obs.get("provider_answered")
    caps.append(_cap("model_gateway", Status.PASS if answered else Status.FAIL,
                     (f"{answered.get('provider')} answered with model {answered.get('model')}"
                      if answered else "no provider answered a real request"),
                     job, "model.provider.answered event + step result"))

    browser_used = "browser.extract" in tools
    caps.append(_cap("playwright", Status.PASS if browser_used else Status.FAIL,
                     "a real Chromium page read ran" if browser_used else "no browser step executed",
                     job, "browser.extract step"))

    recovery = obs.get("recovery") or {}
    recovery_ok = bool(recovery.get("resolutions")) and not recovery.get("duplicate")
    caps.append(_cap("persistence_recovery",
                     Status.PASS if (recovery_ok and resumed == "done") else Status.FAIL,
                     f"resume={resumed}, resolutions={len(recovery.get('resolutions') or [])}, "
                     f"duplicate effect={recovery.get('duplicate')}", job, "phases.recovery"))

    approval_ok = interrupted and bool(obs.get("approval_id")) and resumed == "done"
    caps.append(_cap("approval_and_default_deny", Status.PASS if approval_ok else Status.FAIL,
                     f"approval={obs.get('approval_id')}, denied unregistered tools by registry", job,
                     "phases.start.interrupt"))

    ledger_ok = bool(obs.get("ledger_ok")) and obs.get("receipts_ok") is not False
    caps.append(_cap("audit_and_receipts", Status.PASS if ledger_ok else Status.FAIL,
                     f"ledger ok={obs.get('ledger_ok')}, receipts ok={obs.get('receipts_ok')}", job,
                     "phases.verify"))

    e2e_ok = obs.get("task_status") == "done" and verified
    caps.append(_cap("end_to_end", Status.PASS if e2e_ok else Status.FAIL,
                     f"task status={obs.get('task_status')}, steps verified={verified}", job,
                     "phases.verify.task_status"))

    # Platform: only a Windows job can answer this.
    if platform.lower().startswith("windows"):
        caps.append(_cap("windows_compatibility",
                         Status.PASS if e2e_ok else Status.FAIL,
                         f"scenario ran on {platform}", job, "this job's runner"))
    else:
        caps.append(_cap("windows_compatibility", Status.SKIPPED,
                         f"not a Windows runner ({platform}); the windows-2022 jobs are responsible",
                         job, "see the windows jobs"))

    # OpenHands: this job either ran it, or it is another job's responsibility.
    openhands = obs.get("openhands") or {}
    if openhands.get("executed"):
        created = openhands.get("created_files") or []
        caps.append(_cap("openhands", Status.PASS if created else Status.FAIL,
                         f"executed in mode {openhands.get('mode')}, created {created}", job,
                         "openhands task result"))
    elif openhands.get("skipped"):
        caps.append(_cap("openhands", Status.SKIPPED,
                         f"skipped here ({openhands.get('reason', 'not installed')}); the OpenHands job is responsible",
                         job, "see the openhands job"))
    else:
        caps.append(_cap("openhands", Status.INCOMPLETE,
                         openhands.get("detail", "not verified in this job"), job, "openhands probe"))

    # Ollama: distinguish reachable, present, inferred.
    ollama = obs.get("ollama") or {}
    if not ollama:
        caps.append(_cap("ollama_inference", Status.SKIPPED,
                         "no local provider configured in this job; the ollama job is responsible", job,
                         "see the ollama job"))
    elif ollama.get("inference_ok"):
        caps.append(_cap("ollama_inference", Status.PASS,
                         f"inference completed: {ollama.get('text', '')[:60]!r}", job,
                         "providers --probe-inference"))
    elif ollama.get("model_present"):
        caps.append(_cap("ollama_inference", Status.FAIL,
                         f"model present but inference failed: {ollama.get('detail')}", job,
                         "providers --probe-inference"))
    else:
        caps.append(_cap("ollama_inference", Status.FAIL,
                         f"ollama not usable: {ollama.get('detail')}", job, "providers health"))

    cloud = obs.get("cloud_answered")
    if cloud:
        caps.append(_cap("cloud_provider", Status.PASS,
                         f"{cloud.get('provider')} answered with {cloud.get('model')}", job,
                         "model.provider.answered"))
    else:
        caps.append(_cap("cloud_provider", Status.SKIPPED,
                         "no cloud credential in this environment; not required for acceptance", job,
                         "provider_health"))

    caps.append(_cap("isolated_openhands_mode", Status.SKIPPED,
                     "no agent-server container was started in this job", job, "limitations"))
    return caps


def aggregate(reports: dict[str, dict], *, required: list[str] | None = None,
              targeted: tuple[str, ...] | list[str] = ()) -> dict:
    """Combine per-job evidence into one decision.

    A required capability is PASS only if some job reports PASS for it. A FAIL
    anywhere is kept: a real failure is never overridden by another job's
    success.

    ``targeted`` names the optional capabilities this release enables. They are
    required here, for this decision only, and a name the gate does not know is
    ignored rather than guessed at.
    """
    required = list(required or REQUIRED)
    for name in targeted:
        if name in SPECS and name not in required:
            required.append(name)
    per_capability: dict[str, dict] = {}
    for name in SPECS:
        entries = []
        for job, report in reports.items():
            for item in report.get("capabilities", []):
                if item.get("name") == name:
                    entries.append({**item, "job": item.get("job", job)})
        if not entries:
            status = Status.INCOMPLETE
            chosen = {"name": name, "status": status.value, "detail": "no job reported this capability",
                      "job": "-", "required": SPECS[name].required, "group": SPECS[name].group}
        else:
            failures = [e for e in entries if e["status"] == Status.FAIL.value]
            passes = [e for e in entries if e["status"] == Status.PASS.value]
            if failures:
                chosen = dict(failures[0])
            elif passes:
                chosen = dict(passes[0])
            else:
                chosen = dict(max(entries, key=lambda e: _RANK[Status(e["status"])]))
        per_capability[name] = chosen

    missing = [name for name in required if not _is_evidence(per_capability[name])]
    accepted = not missing
    return {
        "accepted": accepted,
        "required": required,
        "targeted": list(targeted),
        "missing": missing,
        "jobs": sorted(reports),
        "capabilities": per_capability,
        "counts": {
            status.value: sum(1 for c in per_capability.values() if c["status"] == status.value)
            for status in Status
        },
    }


def load_reports(paths: dict[str, str | Path]) -> dict[str, dict]:
    return {job: json.loads(Path(path).read_text(encoding="utf-8")) for job, path in paths.items()}


def exit_code(result: dict) -> int:
    return 0 if result.get("accepted") else 3
