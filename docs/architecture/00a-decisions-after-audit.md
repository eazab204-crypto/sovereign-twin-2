# 00a - Decisions After Audit

**Date:** 25 December 2026, later the same day as the audit
**Read this first.** It records four owner decisions that post-date Reports 1 to 7, and says exactly which passages they supersede. The reports themselves are unchanged, because an audit should show what was known at the time. Where this addendum and a report disagree, this addendum wins.

---

## 1. The no-framework rule is retired

**Decision:** option A from Report 7 section 2. LangGraph and `langchain-core` are adopted for Sovereign Twin 2.0. The rule in the 16 December 2026 specification ("no LangChain, CrewAI, AutoGPT or LlamaIndex, pure Python") no longer applies to v2.

**What this supersedes**

- **Report 7 section 2** ("One decision only the owner can make") is **resolved**. Read it as decided, not open. Options B and C are closed.
- **Report 3 section 2** (LangGraph, ADAPT) stands as written, with the condition removed: the decision is unconditional.
- **Report 6 Phase 3** and the prerequisites table: LangGraph is a planned dependency, not a conditional one. The prerequisite "a written decision on the framework rule" is satisfied.
- **Report 7 section 7 item 1** is answered and can be struck from the owner's list.

**What does not change:** the containment rule. LangGraph remains the workflow engine inside the kernel, not the runtime. The kernel still owns tasks, events, tools, approvals and artifacts, and node functions still may not execute shell, filesystem or browser actions directly.

---

## 2. Licences are not a filter

**Decision:** personal use. Licensing does not gate any choice in this stack.

**What this supersedes**

- **Report 5** stays as delivered, but it is now a **register, not a gate**. It records what is there and what would change later. No entry in it blocks a selection.
- **Report 2 section 2.5** ("Licence cleanliness") should not be read as a selection criterion. The scores remain factual, the column carries no weight in the recommendation.
- **Report 7 Q10** and **section 6**: any framing of licensing as a risk to the choice is withdrawn. The recommendation does not rest on any licence argument.

**The one note worth keeping:** the exposure arrives the day MEHR becomes a subscription product, and it is **model weights more than code**. Six of the seven projects are MIT or Apache-2.0, and MCP is mid-transition between permissive licences. Weights are a different question, and that question is not live now.

---

## 3. Tier 1 is not the whole plan

**Decision:** the five long-term requirements with no provider among the seven projects are **Tier 2 scope**, not a gap in the Tier 1 plan.

**What this supersedes**

- **Report 2 section 2.2** ("Five of the twelve requirements have no provider") is a **scoping statement**, not a criticism of Tier 1. Those five are Windows computer operations, Unity, Blender and 3D production, document and presentation production, and medical imaging. They are the next tier, and they were always going to be native work.
- **Report 7 section 5 item 1** reads the same way. Tier 1 removes engine risk; Tier 2 supplies the work surfaces.
- **Report 7 section 8** ("Closing judgement") keeps its substance: the engine parts are worth taking, and the product is still built rather than adopted. It should not be read as saying Tier 1 is incomplete.

---

## 4. Model routing is decided

**Decision:** the default reasoning model is a **cloud model on a free tier**. The owner's hard constraint is zero spend, and he already holds a Gemini free-tier key plus free options at Groq and OpenRouter. Ollama remains the local fallback when quota runs out or the network drops.

**Why this is the right call, in cost terms:** a 7B Q4 model on this machine generates 5 to 7 tokens per second (Report 1 F.4, cited benchmark), and Ollama's default context on hardware under 24 GiB is 4k tokens (Report 1 E.3). A free cloud tier delivers better reasoning at zero marginal cost and far lower latency. Paying for local capability would mean hardware, not software.

**What this confirms and settles**

- **Report 4 section 5** and **Report 7 Q5**: cloud is the default brain, local is the fallback. Settled.
- **Report 6 Phase 1**: build the provider abstraction first, with the cloud provider as the default route and Ollama as the fallback. The `LocalBackend` rule stands: Ollama or `llama-server`, never both.
- **Report 2 section 2.8** (hardware ceiling) is unchanged. It is the reason for this decision, not a problem it solves.

**One engineering consequence to carry into Phase 1:** free tiers have rate limits and quota exhaustion, so the fallback path is not theoretical. Quota errors must route to the local provider and be visible in the event log, and the owner should see when a task ran on the fallback rather than the default.

---

## 5. Still genuinely open, and needs the owner

1. **WSL2: yes or no.** This decides whether OpenHands is usable at all (Report 6 Phase 6). Cost is roughly 2 to 4 GB of resident memory on a 16 GB machine. Without it, software engineering tasks run on the native agent plus a sandboxed shell, and OpenHands drops to reference only.
2. **Where the vault master key lives.** One secret has to exist outside the database. Only the owner can choose where, and it should be chosen before Phase 0, not after.
3. **Which cloud provider and model is the default**, given free-tier limits. Gemini, Groq and OpenRouter differ in rate limits, context size and tool-calling reliability. The architecture is provider-agnostic; the choice sets day-to-day quality.

Nothing else in the plan waits on a decision. Phase 0 can start today.

---

## 6. What a specialist should focus on when reviewing

Review the contracts and the boundaries, not the component choices. The stack is settled and every part of it is mainstream. What decides whether this system is any good is whether the Task, Event, ToolCall and Artifact schemas (Report 4 section 4) are right, whether the approval ladder actually fails closed (Report 4 section 6), and whether the recovery tests in Report 6 can genuinely fail. Those are the parts that are ours, and the parts that no upstream project will fix for us. Two specific things worth a hard look: the claim in Report 4 that `sandbox only` is non-negotiable in every permission mode, and the "untrusted input taints the task" rule that stops fetched content from reaching a tool that spends money or sends a message without approval. If either of those is wrong, the rest of the design is decoration.
