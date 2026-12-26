# Dependency and licence register

Personal-use project: licensing does not gate selection. It is still recorded
accurately, because that changes the day this becomes a product.

## Runtime dependencies (pinned)

| Package | Version | Licence | Why |
|---|---|---|---|
| `langgraph` | 1.2.25 | MIT | workflow orchestration |
| `langgraph-checkpoint-sqlite` | 3.1.3 | MIT | workflow checkpoints |
| `langchain-core` | 1.7.7 (transitive) | MIT | LangGraph dependency |
| `mcp` | 2.3.0 | MIT | MCP client and server |
| `playwright` | 1.66.1 | Apache-2.0 | browser automation |
| `jsonschema` | 4.26.0 | MIT | schema validation |
| `structlog` | 26.1.0 | MIT / Apache-2.0 | structured logging |
| `python-ulid` | 4.0.1 | MIT | identifiers |
| `pydantic` | 2.14.4 | MIT | data models |
| `httpx` | 0.29.0 | BSD-3-Clause | HTTP client |
| `tzdata` | 2026.6 | Apache-2.0 | IANA timezone data on Windows |

## Optional extra

| Package | Version range | Licence | Note |
|---|---|---|---|
| `openhands-sdk` | >=1.73,<2 | MIT | requires Python >= 3.12 |
| `openhands-tools` | >=1.73,<2 | MIT | standard tool implementations |

## Windows Host Agent extra (Phase 1, T1)

Added by T1. Windows-only packages carry `sys_platform == "win32"` markers in
both manifests, so the Phase 0 Linux install path is unchanged. Licence values
below were read from the package metadata on PyPI, with the source named.

| Package | Version | Licence | Source of the licence value | Why |
|---|---|---|---|---|
| `pywinauto` | 0.6.9 | BSD-3-Clause | PyPI JSON classifier `License :: OSI Approved :: BSD License`; repo `LICENSE` | the desktop provider (D1) |
| `Pillow` | 13.0.0 | MIT-CMU | PyPI JSON `license_expression: MIT-CMU`; repo `LICENSE` | screenshot processing |
| `pywin32` | 312 | PSF-2.0 | PyPI JSON `license: PSF`; classifier `Python Software Foundation License` | job objects, session state, last-input time |
| `comtypes` | 1.5.1 | MIT | PyPI JSON `license_expression: MIT`; repo `LICENSE.txt` | COM/UIA binding under pywinauto's uia backend |
| `psutil` | 7.2.2 | BSD-3-Clause | PyPI JSON `license: BSD-3-Clause`; repo `LICENSE` | child supervision in the guard |

None of the five is GPL or AGPL. `pywin32` and `comtypes` are pulled by
pywinauto anyway; they are pinned explicitly so the native gate records the
versions the containment design was written against.

Transitive packages come with their own licences (mostly MIT/BSD/Apache-2.0);
`pip install` resolves them. No GPL or AGPL package is a direct dependency.

## Attribution

MIT and Apache-2.0 require preserving copyright notices. Because these are
installed packages rather than vendored source, the notices live in the installed
distributions. If any upstream code is ever copied into this repository rather
than imported, its header and licence text must be added here at that point.

## Model weights and services

No model weights are distributed with this repository. Free-tier providers
(OpenRouter, Groq, Google) are used through their APIs under their own terms.
Local inference uses Ollama with a model the owner pulls.
