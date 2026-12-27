"""The desktop worker: one request at a time, and no authority of its own (T5).

The worker is the only process that holds a pywinauto session. It is deliberately
stupid:

* it reads one JSON object per line, performs exactly one provider call, and
  writes one JSON object back;
* it holds **no policy, no ledger, no lease and no availability grant** - those
  live in the parent, which is what makes the guard the single authority;
* it keeps serving after a failed request, because a stale reference is a normal
  answer, not a reason to die.

Containment, deadlines and termination are the parent's business: this process
is spawned suspended, assigned to the job, and resumed by the guard.
"""

from __future__ import annotations

import json
import sys
from dataclasses import asdict, dataclass
from typing import Any, IO, Protocol

from .errors import HostError, HostUnavailable, StaleRef
from .windows_backend import ACTIONS, ElementIdentity, Rect


@dataclass(frozen=True)
class WorkerRequest:
    request_id: str
    action: str
    window_handle: int
    identity: ElementIdentity
    kwargs: dict[str, Any]

    @classmethod
    def from_json(cls, payload: dict[str, Any]) -> "WorkerRequest":
        action = str(payload.get("action") or "")
        if action not in ACTIONS:
            raise HostUnavailable(f"unknown action {action!r}")
        identity_payload = payload.get("identity") or {}
        rect_payload = identity_payload.get("rect") or {}
        identity = ElementIdentity(
            window_handle=int(identity_payload.get("window_handle", payload.get("window_handle", 0)) or 0),
            control_type=str(identity_payload.get("control_type") or ""),
            automation_id=str(identity_payload.get("automation_id") or ""),
            name=str(identity_payload.get("name") or ""),
            class_name=str(identity_payload.get("class_name") or ""),
            rect=Rect(*[int(rect_payload.get(key, 0) or 0) for key in ("left", "top", "right", "bottom")]),
            runtime_id=tuple(str(part) for part in identity_payload["runtime_id"])
            if identity_payload.get("runtime_id") else None,
        )
        kwargs = {key: value for key, value in payload.items()
                  if key not in {"id", "request_id", "action", "window_handle", "identity"}}
        return cls(
            request_id=str(payload.get("id") or payload.get("request_id") or ""),
            action=action,
            window_handle=int(payload.get("window_handle") or identity.window_handle or 0),
            identity=identity,
            kwargs=kwargs,
        )


@dataclass(frozen=True)
class WorkerResponse:
    request_id: str
    ok: bool
    result: dict[str, Any] | None = None
    error: str | None = None
    message: str | None = None

    def to_json(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"id": self.request_id, "ok": self.ok}
        if self.result is not None:
            payload["result"] = self.result
        if self.error is not None:
            payload["error"] = self.error
        if self.message is not None:
            payload["message"] = self.message
        return payload


class BackendLike(Protocol):
    def invoke(self, window_handle: int, identity: ElementIdentity, action: str,
               **kwargs: Any) -> dict[str, Any]: ...


def handle(request: WorkerRequest, backend: BackendLike) -> WorkerResponse:
    """Perform one request and describe the outcome. Never raises."""
    try:
        result = backend.invoke(request.window_handle, request.identity,
                                request.action, **request.kwargs)
        return WorkerResponse(request_id=request.request_id, ok=True, result=dict(result))
    except StaleRef as exc:
        return WorkerResponse(request.request_id, False, error="StaleRef", message=str(exc))
    except HostError as exc:
        return WorkerResponse(request.request_id, False, error=type(exc).__name__, message=str(exc))
    except Exception as exc:  # an unclassified failure is still an answer
        return WorkerResponse(request.request_id, False, error="WorkerFailure",
                              message=f"{type(exc).__name__}: {exc}")


def serve(reader: IO[str], writer: IO[str], backend: BackendLike, *,
          max_requests: int | None = None) -> int:
    """Serve JSON lines until the input closes. Returns the number served.

    Note what is not a parameter: there is no availability service, no lease and
    no ledger. The worker cannot consult policy because it is not given any.
    """
    served = 0
    for line in reader:
        line = line.strip()
        if not line:
            continue
        try:
            payload = json.loads(line)
        except json.JSONDecodeError as exc:
            response = WorkerResponse("", False, error="BadRequest", message=f"invalid JSON: {exc}")
        else:
            try:
                request = WorkerRequest.from_json(payload)
            except HostError as exc:
                response = WorkerResponse(str(payload.get("id") or ""), False,
                                          error=type(exc).__name__, message=str(exc))
            else:
                response = handle(request, backend)
        writer.write(json.dumps(response.to_json()) + "\n")
        writer.flush()
        served += 1
        if max_requests is not None and served >= max_requests:
            break
    return served


def main(argv: list[str] | None = None) -> int:
    """The child process entry point: ``python -m sovereign_twin.host.windows_worker``."""
    from .windows_backend import PywinautoBackend

    backend = PywinautoBackend()
    if not PywinautoBackend.available():
        # Say so on the protocol channel, then exit: a parent that dispatched to
        # a worker with no provider must learn it from the answer, not a timeout.
        writer = sys.stdout
        writer.write(json.dumps({"id": "", "ok": False, "error": "HostUnavailable",
                                 "message": "no Windows desktop provider is available"}) + "\n")
        writer.flush()
        return 2
    return serve(sys.stdin, sys.stdout, backend)


if __name__ == "__main__":  # pragma: no cover - process entry
    raise SystemExit(main())
