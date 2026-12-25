# Dependency and licence register

Verified against the package metadata on PyPI on 25 December 2026. This register
records what is installed, what each dependency is for, and what would change if
this stopped being personal use.

## Installed at runtime

| Package | Version | Licence | Requires Python | Why it is here |
|---|---|---|---|---|
| `pydantic` | 2.14.4 | MIT | >=3.10 | explicit schemas, strict validation, immutable contracts |
| `pydantic-core` | 2.50.5 | MIT | >=3.10 | pydantic's Rust core, pulled in by pydantic |
| `annotated-types` | (as pinned by pydantic) | MIT | >=3.9 | type metadata used by pydantic |
| `typing-extensions` | (as pinned by pydantic) | PSF-2.0 | >=3.9 | typing backports |
| `typing-inspection` | (as pinned by pydantic) | MIT | >=3.9 | runtime type inspection used by pydantic |
| `tzdata` | 2026.6 | public domain (IANA tz database) | >=2 | IANA time zones on Windows, where `zoneinfo` has no system database |

`requirements.txt` pins `pydantic==2.14.4` and `tzdata==2026.6` directly; the
transitive set is pinned by pydantic itself. No package here has a paid tier, a
network requirement or a runtime licence key.

## Installed for development only

| Package | Version | Licence | Why |
|---|---|---|---|
| `pytest` | 9.2.0 | MIT | the test suite |

## Standard library used

`sqlite3`, `json`, `hashlib`, `zoneinfo`, `datetime`, `threading`, `contextvars`,
`logging`, `subprocess`, `tempfile`, `argparse`, `secrets`, `time`, `pathlib`,
`dataclasses`, `enum`, `typing`, `contextlib`, `re`, `ast` (tests only).

Nothing in the kernel reaches the network. There is no HTTP client, no model SDK
and no browser library in this milestone.

## Not installed, and why

| Tier 1 project | Status | Role when adopted |
|---|---|---|
| LangGraph (+ `langchain-core`) | Approved, not installed | workflow execution inside the kernel. Nodes call the kernel's tool layer; they do not execute tools themselves |
| MCP SDK | Not installed | tool transport. The registry that refuses unregistered servers and changed schemas is already in place |
| Playwright | Not installed | browser automation, Phase 4 |
| Ollama | Not installed | local inference fallback, Phase 1 |
| OpenHands SDK | Not installed | software engineering backend, Phase 6, depends on the WSL2 decision |
| OpenClaw | Reference only | not a dependency |

Each of these gets a row in this register, with a verified version and licence,
on the day it is added. The register is a gate on the diff, not a formality.

## Licensing position

The owner's decision, recorded in `docs/architecture/00a-decisions-after-audit.md`:
this is personal use, so licensing does not filter a choice in this stack. The
register exists so that the position can be re-examined later rather than
forgotten.

The one note that stays: the exposure, if it ever arrives, comes with a product,
and it is model weights more than code. Everything installed here is MIT or
public domain.

## Reproducibility

```
python -m venv .venv
pip install -r requirements-dev.txt
python -m pytest tests -q
```

`requirements.txt` pins exact versions. There is no lock file yet; adding one
(`pip freeze` or `uv lock`) is a Phase 1 task, and the blueprint already calls for
`uv` at that point.
