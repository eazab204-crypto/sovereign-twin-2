# Idempotency, retries and crash recovery

Source: `st/runtime/idempotency.py`, `st/runtime/executor.py`,
`st/runtime/recovery.py`.

This is the part of the foundation that decides whether the system can be trusted
with a side effect.

## Three identifiers, three jobs

| Identifier | Lifetime | Used for |
|---|---|---|
| `correlation_id` | one owner-visible request, spans tasks | grouping in the log |
| `logical_operation_id` | one operation that must happen at most once | the operation row's key |
| `attempt_id` | one try | attempts, never identity |

## The key

```
idempotency_key = sha256( canonical_json( {
    key_version, project_id, logical_operation_id, tool_name, arguments
} ) )
```

The attempt is deliberately absent. Consequences, all covered by tests:

- a retry of the same logical operation produces the same key and cannot run
  twice;
- two genuinely separate operations with identical arguments produce different
  keys and both run;
- changing any argument changes the key, so a modified action is a new operation,
  not a retry.

`attempt_id` is generated per try, is unique, and is recorded on the attempt row
and on every event the attempt writes.

## The execution protocol

```
1. find the operation by idempotency key
2. succeeded            -> append action.deduplicated, return the stored result, do not call the tool
3. in flight            -> refuse: an attempt is already running
4. needs reconciliation -> refuse: recovery must run first
5. failed permanently   -> refuse: terminal
6. otherwise            -> in ONE transaction: create the operation row,
                           start the attempt, append action.attempt_started
7. call the tool          (the side effect happens here)
8. in one transaction: append action.completed, mark the attempt succeeded,
   store the receipt
```

Steps 6 and 8 are single transactions on purpose. If the operation row and the
attempt row were written separately, a second caller could observe a fresh
operation with no attempt and start a duplicate. A concurrency test starts four
threads on the same logical operation and asserts exactly one side effect.

If the process dies between 6 and 8, the attempt stays `in_flight` and the
operation is unresolved. That is the state recovery exists for.

## Recovery

`RecoveryService.scan()` runs at kernel start and looks for operations that are
`in_flight` with recovery state `not_required`, which is precisely "an attempt
started and nothing was recorded after it". Each is marked
`needs_reconciliation` and an event is written. Only the scan may reinterpret
that state; a normal caller that sees `in_flight` is refused instead.

`reconcile()` then chooses by what the tool declared, never by guessing:

| Tool declaration | Action | Result state |
|---|---|---|
| `side_effect` is `none` or `idempotent` | retry with the same key | `reconciled_succeeded` |
| `supports_side_effect_verification` and the verifier returns `True` | do not repeat; record the confirmation | `reconciled_succeeded` |
| verifier returns `False` | the effect did not happen; retry | `reconciled_succeeded` |
| verifier returns `None` | cannot tell | `requires_manual_review` |
| verifier raises | cannot tell | `requires_manual_review` |
| irreversible with no verifier | cannot tell | `requires_manual_review` |
| tool no longer registered | cannot tell | `requires_manual_review` |

`requires_manual_review` is the only branch that never resolves on its own, and
that is the point: the kernel does not repeat an irreversible action it cannot
verify. The operation stays visible in `kernel.review_queue()`, and a second
`recover()` reports it as outstanding rather than silently forgetting it.

## Which operations need tool-level idempotency or verification

A tool must declare one of these at registration, and the declaration is what
recovery acts on:

- **`none`**: pure reads. Repeating is harmless, so a retry is always safe.
- **`idempotent`**: repeating is safe by contract (an upsert keyed by the
  idempotency key, a set rather than an increment). The tool owner asserts it.
- **`reversible`**: repeating has an undo path. Treated like irreversible during
  recovery unless a verifier is supplied, because an undo path that has not been
  exercised is not evidence.
- **`irreversible`**: money, messages, deletes. Never repeated automatically. A
  verifier is strongly recommended, and without one the operation ends in manual
  review.

For anything irreversible, supply a verifier that answers one question from
outside the kernel: did this specific effect happen? A bank statement line, a
sent-message id, a row that should exist. The verifier is the difference between
a system that can recover and a system that asks a human every time.

## Worked example (from the demo and the tests)

1. A child process starts an irreversible transfer of 25. The attempt row is
   committed, then the handler writes its side effect and calls `os._exit(9)`.
2. The parent restarts and scans: one operation is unresolved.
3. Variant A, tool has a verifier that finds the effect: `reconciled_succeeded`,
   the handler is **not** called again, one side effect on disk.
4. Variant B, tool has no verifier: `requires_manual_review`, one side effect on
   disk, and the operation is in the review queue.
5. In both cases the chain verifies and the receipt shows the attempt count.

## Retry safety outside recovery

A retryable failure (`ToolFailure(retryable=True)` or `ToolTimeout`) leaves the
operation `failed_retryable` with the same key, so the next call is a new attempt
on the same logical operation. A permanent failure leaves it
`failed_permanent` and the next call is refused without calling the tool.
