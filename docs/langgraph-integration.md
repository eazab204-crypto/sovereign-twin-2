# LangGraph integration

## Graph

```
START -> plan -> authorize -> approval_gate? -> execute -> verify -> (authorize | finalize)
                       |                                               ^
                       +-----------------------------------------------+
```

| Node | Does | Cannot do |
|---|---|---|
| `plan` | Uses a provided plan, or asks the model gateway for one against the live tool catalogue | Invent a tool name: unregistered names are rejected |
| `authorize` | Evaluates policy for the next step | Execute anything |
| `approval_gate` | Creates the pending approval and calls `interrupt()` | Decide the approval itself |
| `execute` | Calls `ToolExecutor` | Bypass the executor |
| `verify` | Re-reads the operation and the ledger, re-hashes artifacts | Trust the executor's own return value |
| `finalize` | Writes the report and closes the task | Mark a failed run as done |

## Checkpointing and resumption

`SqliteSaver` writes to `ST_CHECKPOINT_PATH`, a separate SQLite file from the
ledger. The thread id is the task id, so a new process with the same data
directory continues the same workflow.

Demonstrated in the acceptance run: process 1 planned, executed two steps and
paused on an approval; process 2 (a separate interpreter) resumed from the
checkpoint, executed the approved step, verified it and finished the task.

## Interrupts

`interrupt()` is called in exactly one node, so "pausing for the owner" is a
property of the graph rather than a convention scattered through the code. The
resume payload is `{"approved": bool, "decided_by": str, "note": str}`; the node
records the decision through `ApprovalService`, which refuses any identity that
looks like the system itself.

## Why the checkpoint is not the ledger

A checkpoint is mutable engine state that is meant to be rewritten; the ledger is
append-only evidence. They are stored separately on purpose. Recovery does not
read checkpoints for anything that could repeat a side effect: that is the
operation table's job.
