# Windows installation guide

Target machine: Windows 10 Pro 22H2, Intel Core i7-8665U, 16 GB RAM, Python 3.12.x.

## 1. Install the runtime (no administrator rights needed)

```powershell
cd $env:USERPROFILE
git clone https://github.com/eazab204-crypto/sovereign-twin-2.git
cd sovereign-twin-2
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements-dev.txt
python -m playwright install chromium
```

`playwright install chromium` downloads about 130 MB into
`%USERPROFILE%\AppData\Local\ms-playwright`. Nothing else needs to be installed
for the default configuration.

## 2. Configure

```powershell
Copy-Item .env.example .env
notepad .env
```

Set at least one free-tier key (`ST_OPENROUTER_API_KEY`, `ST_GROQ_API_KEY` or
`ST_GEMINI_API_KEY`). Leave the rest at their defaults. `.env` is gitignored; never
commit it.

Load it into the shell before running commands:

```powershell
Get-Content .env | Where-Object { $_ -match '^\s*[^#].*=' } | ForEach-Object {
  $name, $value = $_ -split '=', 2
  [Environment]::SetEnvironmentVariable($name.Trim(), $value.Trim(), 'Process')
}
```

## 3. Verify

```powershell
python -m sovereign_twin init
python -m sovereign_twin providers
python -m sovereign_twin tools
python -m sovereign_twin mcp
python -m pytest tests -q
python -m sovereign_twin acceptance
```

`providers` must show at least one provider with `"available": true` before the
acceptance run can plan with a model. Ollama is optional; without it the local
fallback item stays INCOMPLETE.

## 4. Ollama (local fallback, optional)

This is the one step CI cannot do for you. Ollama is proven end to end on the
Linux CI job, but not on a Windows runner: the hosted `windows-2022` image runs
Windows containers only (the Linux image fails with "no matching manifest"), and
the vendor installer download stalls on that network. Installing it here is
therefore the only way to confirm the local provider on Windows, and
`python -m sovereign_twin providers` tells you plainly whether it worked.

```powershell
winget install Ollama.Ollama
ollama pull qwen2.5:0.5b
ollama list
```

The server listens on `http://127.0.0.1:11434`. `python -m sovereign_twin
providers` should then report `ollama` as available with the model present.
Costs: about 400 MB of disk for the 0.5B model, roughly 1 GB of RAM while it is
serving. Nothing runs it unless the cloud providers fail.

## 5. OpenHands: two modes, one decision

**Direct mode (default, no extra install beyond the extra).**

```powershell
pip install ".[openhands]"
$env:ST_OPENHANDS_MODE = "local"
python -m sovereign_twin openhands-probe
```

What this costs: nothing extra in disk or RAM beyond the model call. What it
means: the agent runs as your Windows user and can read, change and delete
anything that user can reach. There is no sandbox. Every run still passes the
approval gate. Upstream verifies this mode on Windows 11; this machine is Windows
10, so the first real run here is the proof, and the acceptance run will say
plainly whether it worked.

**Isolated mode (WSL2 + Docker).** Choose this if you want the agent's filesystem
reach limited by a container rather than by your user account.

Run these from an **Administrator** PowerShell (right-click Start → "Windows
PowerShell (Admin)"). They need admin rights and a restart; nobody else should run
them for you.

```powershell
# 1. Enable the two Windows features WSL2 needs. Reboot afterwards. (~1 min)
dism.exe /online /enable-feature /featurename:Microsoft-Windows-Subsystem-Linux /all /norestart
dism.exe /online /enable-feature /featurename:VirtualMachinePlatform /all /norestart

# 2. After the reboot, make WSL2 the default version. (~10 s)
wsl --set-default-version 2

# 3. Install the WSL2 kernel update package, then Ubuntu. (~2 min, ~600 MB)
wsl --update
wsl --install -d Ubuntu-22.04
```

```powershell
# 4. Inside Ubuntu, install Docker Engine. (~5 min, ~1.5 GB)
wsl -d Ubuntu-22.04
sudo apt-get update
sudo apt-get install -y docker.io
sudo usermod -aG docker $USER
exit
```

```powershell
# 5. Back in Windows, confirm Docker answers from WSL.
wsl -d Ubuntu-22.04 -- docker version
```

Costs on this machine: roughly 2 to 4 GB of resident memory while WSL2 and the
container are running, about 2 GB of disk for the kernel, Ubuntu and Docker, and
one restart. On 16 GB that is acceptable if you are not also running a local
model at the same time; do not run Ollama and an OpenHands container together.

Then point the runtime at the agent server:

```powershell
$env:ST_OPENHANDS_MODE = "remote"
$env:ST_OPENHANDS_HOST = "http://127.0.0.1:<agent-server-port>"
$env:ST_OPENHANDS_API_KEY = "<session key the server prints>"
python -m sovereign_twin openhands-probe
```

`openhands-probe` reports `remote_reachable`. If it says false, the adapter
refuses to run rather than silently falling back to direct mode.

## 6. Known Windows notes

- `python` in a fresh shell may point at the Store stub; use `py -3.12` or the
  activated virtual environment.
- PowerShell is not bash: use `;` rather than `&&`, and quote paths with spaces.
- The database and artifacts live under `.\data` and `.\artifacts` by default;
  both are gitignored.
- `python -m sovereign_twin acceptance` exits 3 when a Definition-of-Done item is
  INCOMPLETE; the JSON report says which one and why.
