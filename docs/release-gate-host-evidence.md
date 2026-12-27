# The release gate and the host capability

How a release decision obtains Windows Host Agent evidence, what makes that evidence
valid, and what happens when it is not. This is the integration the Phase 1 closure
brief asked for, and it is deliberately thin: the workflow collects and passes
evidence on, and one module decides whether the evidence belongs to this commit.

## What is authoritative

`sovereign_twin.acceptance.gate` remains the only acceptance authority. It already
knows four statuses, the required list, and the difference between "not verified
here" and "failed here". Nothing in this integration duplicates that logic in YAML.

Two narrower pieces sit around it:

- `sovereign_twin.acceptance.evidence` answers one question: **is this artifact
  evidence for the commit being released?** It checks that the artifact directory
  and `host-acceptance.json` exist, that the file parses, that its `commit` is the
  release candidate's full SHA, that the workflow run that produced it ran on that
  same SHA, and that it carries a `windows_host_agent` capability at all. It decides
  nothing about PASS or FAIL: a report that failed its own tests is valid evidence
  of a failure.
- `.github/workflows/release-gate.yml` waits for the host run of this commit,
  downloads `phase1-windows-host` **from that run id**, and calls the two modules.
  No decision logic lives in the workflow.

## How the target is chosen

A release either enables the Windows Host Agent or it does not, and the workflow says
which in one place: the `TARGET_HOST_AGENT` environment value, from the
`workflow_dispatch` input of the same name and defaulting to `true` on push, because
this branch ships Phase 1.

- **Targeted.** The host step runs: it waits up to thirty minutes for a
  `windows-host.yml` run whose `headSha` is this commit, requires its conclusion to
  be `success`, downloads the artifact from that run id, and validates it. The
  aggregate step then adds `--report host=...` and `--target windows_host_agent`, so
  the gate treats the capability as required for this decision only.
- **Not targeted.** The host step is skipped, no host report is passed, and the gate
  is invoked exactly as Phase 0 invoked it before. An unrelated release is not
  blocked by the host's absence, and its acceptance is unchanged.

## Why it fails closed

Each of these ends the release decision, with a message naming the reason:

| Situation | What happens |
|---|---|
| no host run for this commit | the step exits 1: "the Windows Host Agent has no run for SHA" |
| the host run did not succeed | the step exits 1: "did not succeed for SHA: <status conclusion>" |
| the artifact is missing from that run | `gh run download` fails, the step fails |
| the report is not JSON, or has no commit | the collector exits 3 and writes nothing |
| the report is for another commit | the collector exits 3 and prints both SHAs |
| the run's `headSha` is another commit | the collector exits 3 and prints both SHAs |
| the report has no `windows_host_agent` entry | the collector exits 3 and lists what it does carry |
| the report says FAIL | the collector passes it, the gate refuses the release |
| the report says PASS with nothing executed | the gate refuses it: a PASS with no tests behind it is not evidence |

The last two are the point of the split. The collector's job is provenance; the
gate's job is judgement. A stale artifact cannot pass the first, and a green-looking
report with nothing behind it cannot pass the second.

## What this integration does not claim

- It does not make the host job's own result an acceptance decision. The host job's
  capability step already refuses a run where the native tests did not execute; the
  gate is the second, independent check.
- It does not exercise the integrity boundary. The `windows-2022` runner is at High
  integrity, and its own report says so (`posture.establishes_integrity_boundary:
  false`). That boundary is E3, from the owner's machine, at `4f37150`.
- It does not turn Windows Server evidence into Windows 10 evidence. The runner's
  result is E2 and the documents say so.

## How it is tested

`tests/test_release_gate_integration.py` drives the real collector and the real gate
against real files for every row of the table above: matching evidence accepted,
missing directory, missing file, malformed JSON, another commit's report, a run on
another commit, a report without the capability, a short SHA, a FAIL report, a PASS
with nothing executed, and both non-targeted cases. Two further tests parse the
workflow file and assert that the host step is conditional, that the aggregate step
passes `--target windows_host_agent`, that the artifact comes from the resolved run
id, and that the job's permissions are read-only. Those two are static checks, not an
end-to-end run, and they are labelled as such.

The end-to-end evidence is the real workflow: at the commit this file ships with, the
release gate waits for the host job of that commit, downloads its artifact, validates
it, and returns a decision. That run is linked from the closure report rather than
described here, because a link in a document goes stale and the Actions page does not.
