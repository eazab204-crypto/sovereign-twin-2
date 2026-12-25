# Changed files

Base: `main` at 0400c07. Branch: `phase-0-reuse-first`.

## Summary

```
 88 files changed, 7630 insertions(+), 84 deletions(-)
```

## Files

```
A	.env.example
A	.github/workflows/acceptance.yml
A	.github/workflows/windows.yml
M	.gitignore
M	README.md
A	config/mcp-servers.example.json
A	docs/acceptance-report.md
A	docs/architecture.md
A	docs/dependency-license-register.md
A	docs/integration-register.md
A	docs/langgraph-integration.md
A	docs/limitations.md
A	docs/mcp-gateway.md
A	docs/model-providers.md
A	docs/openhands-adapter.md
A	docs/performance.md
A	docs/persistence-recovery.md
A	docs/phase-0-report.md
A	docs/playwright-adapter.md
A	docs/security-approval.md
A	docs/windows-install.md
A	pyproject.toml
M	requirements-dev.txt
M	requirements.txt
A	scripts/run_acceptance.ps1
A	scripts/run_acceptance.sh
A	src/sovereign_twin/__init__.py
A	src/sovereign_twin/__main__.py
A	src/sovereign_twin/acceptance/__init__.py
A	src/sovereign_twin/acceptance/local_site.py
A	src/sovereign_twin/acceptance/scenario.py
A	src/sovereign_twin/app.py
A	src/sovereign_twin/artifacts.py
A	src/sovereign_twin/browser/__init__.py
A	src/sovereign_twin/browser/playwright_engine.py
A	src/sovereign_twin/cli.py
A	src/sovereign_twin/clock.py
A	src/sovereign_twin/config.py
A	src/sovereign_twin/context.py
A	src/sovereign_twin/errors.py
A	src/sovereign_twin/execution/__init__.py
A	src/sovereign_twin/execution/executor.py
A	src/sovereign_twin/execution/operations.py
A	src/sovereign_twin/execution/receipts.py
A	src/sovereign_twin/execution/recovery.py
A	src/sovereign_twin/ids.py
A	src/sovereign_twin/ledger.py
A	src/sovereign_twin/logging.py
A	src/sovereign_twin/mcp_gateway/__init__.py
A	src/sovereign_twin/mcp_gateway/config.py
A	src/sovereign_twin/mcp_gateway/gateway.py
A	src/sovereign_twin/mcp_gateway/servers/__init__.py
A	src/sovereign_twin/mcp_gateway/servers/workspace_tools.py
A	src/sovereign_twin/migrations.py
A	src/sovereign_twin/migrations/0001_initial.sql
A	src/sovereign_twin/native_tools.py
A	src/sovereign_twin/policy/__init__.py
A	src/sovereign_twin/policy/approvals.py
A	src/sovereign_twin/policy/engine.py
A	src/sovereign_twin/policy/registry.py
A	src/sovereign_twin/providers/__init__.py
A	src/sovereign_twin/providers/base.py
A	src/sovereign_twin/providers/gateway.py
A	src/sovereign_twin/providers/gemini.py
A	src/sovereign_twin/providers/groq.py
A	src/sovereign_twin/providers/ollama.py
A	src/sovereign_twin/providers/openai_compat.py
A	src/sovereign_twin/providers/openrouter.py
A	src/sovereign_twin/software/__init__.py
A	src/sovereign_twin/software/openhands_backend.py
A	src/sovereign_twin/store.py
A	src/sovereign_twin/tasks.py
A	src/sovereign_twin/workflow/__init__.py
A	src/sovereign_twin/workflow/graph.py
A	src/sovereign_twin/workflow/nodes.py
A	src/sovereign_twin/workflow/state.py
A	tests/conftest.py
A	tests/test_approvals.py
A	tests/test_browser.py
A	tests/test_executor.py
A	tests/test_ledger.py
A	tests/test_logging.py
A	tests/test_mcp_gateway.py
A	tests/test_policy.py
A	tests/test_providers.py
A	tests/test_recovery.py
A	tests/test_tasks_and_store.py
A	tests/test_workflow.py
```
