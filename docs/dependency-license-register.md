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
