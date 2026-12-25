# Approved architecture inputs

These three documents were produced by an external audit of the Tier 1 stack and
approved by the project owner. They are included unchanged, because Phase 0 must
be reviewable against the architecture it implements.

| File | What it is |
|---|---|
| `00a-decisions-after-audit.md` | Four owner decisions taken after the audit. **Read this first**: where it disagrees with a report, it wins |
| `04-foundation-architecture.md` | Proposed foundation architecture: layers, the four contracts, security zones, deployment topology |
| `06-implementation-blueprint.md` | Phase plan and acceptance criteria for each phase |

One redaction was applied for publication: the deployment section of report 04
named a local Windows user profile path. It now reads `%USERPROFILE%` instead.
Nothing else was changed.
