#!/usr/bin/env bash
# One-command acceptance run on Linux or macOS.
set -euo pipefail
if [ -f .env ]; then set -a; . ./.env; set +a; fi
python -m sovereign_twin init
python -m sovereign_twin providers
python -m sovereign_twin acceptance --json-out acceptance-report.json
