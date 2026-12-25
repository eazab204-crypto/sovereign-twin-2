# One-command acceptance run on Windows.
# Usage: .\scripts\run_acceptance.ps1
$ErrorActionPreference = "Stop"
if (Test-Path .env) {
    Get-Content .env | Where-Object { $_ -match '^\s*[^#].*=' } | ForEach-Object {
        $name, $value = $_ -split '=', 2
        [Environment]::SetEnvironmentVariable($name.Trim(), $value.Trim(), 'Process')
    }
}
python -m sovereign_twin init
python -m sovereign_twin providers
python -m sovereign_twin acceptance --json-out acceptance-report.json
exit $LASTEXITCODE
