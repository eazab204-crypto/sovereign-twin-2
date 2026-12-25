# Event ledger and integrity

Source: `st/store/events.py`, `st/contracts/event.py`, `st/store/checkpoints.py`.

## The rule

If an action is not in the ledger, the kernel's position is that it did not
happen. Every meaningful transition writes exactly one event, in the same
transaction as the state change it describes.

## Envelope

| Field | Meaning |
|---|---|
| `event_id` | `evt_` ULID |
| `event_type` | one of 23 known types; an unknown type is a validation error, not a silent row |
| `schema_version` | payload shape version (currently 1) |
| `sequence` | 1-based position, gapless, the table's primary key |
| `occurred_at` | timezone-aware UTC |
| `local_tz`, `local_utc_offset_minutes` | the IANA zone and the offset in force at that instant; validated against each other |
| `actor` | `ActorIdentity` |
| `project_id`, `task_id` | scope |
| `correlation_id`, `logical_operation_id`, `attempt_id` | the identifier triple |
| `payload` | JSON object, no credentials |
| `prev_hash` | hash of the previous event, or the genesis hash |
| `hash` | hash of this envelope |

Known event types: `kernel.started`, `project.created`, `task.created`,
`task.transitioned`, `task.tainted`, `task.artifact_recorded`,
`tool.registered`, `mcp.server_registered`, `action.requested`,
`action.approval_required`, `action.approval_decided`, `action.denied`,
`action.attempt_started`, `action.completed`, `action.failed`,
`action.deduplicated`, `recovery.scan_completed`,
`recovery.reconciliation_required`, `recovery.reconciled`,
`recovery.retry_scheduled`, `recovery.manual_review_required`,
`integrity.checkpoint_created`, `ledger.verified`.

## Hashing

```
hash = "sha256:" + sha256( canonical_json( envelope without the hash field ) )
```

Canonical JSON means sorted keys, no insignificant whitespace, UTF-8, no ASCII
escaping, NaN rejected. There is exactly one implementation
(`st/contracts/canonical.py`) and every hash uses it. If two components disagreed
about canonicalisation the chain would be worthless, so there is nowhere else to
look.

The genesis hash is `sha256:` followed by 64 zeros.

## What verification detects

`EventLedger.verify_chain()` walks the table in sequence order and checks four
things per event:

1. **Modified**: recompute the hash from the stored fields and compare. A changed
   payload, actor, timestamp or identifier fails here.
2. **Missing**: the sequence must be contiguous from 1. A deleted event leaves a
   gap.
3. **Reordered**: `prev_hash` must equal the previous event's hash. If it instead
   equals the hash two positions back, the event was moved and the failure is
   reported as `reordered` rather than a generic broken link.
4. **Duplicate**: an event id or hash that has already been seen.

The result is a `ChainVerification` with `ok`, the count checked, the head, the
first divergence sequence and up to 50 failures. `require_ok()` raises
`LedgerIntegrityError` with the first divergence.

Deleting and editing are also refused at the database level: triggers on the
`events` table abort `UPDATE` and `DELETE`, and the primary key is the sequence
number, so a gap or a duplicate cannot be written quietly.

## What verification does not do

A hash chain detects modification. It does **not** stop an attacker who owns the
database file from rewriting events and recomputing every hash. This is stated in
the code, in this document and in a test that performs exactly that rewrite and
asserts the chain still verifies. The protection against it is external.

## External checkpoints

`integrity_checkpoints` pins the chain head: `checkpoint_id`, `created_at`,
`upto_seq`, `head_hash`, `algorithm` (`sha256-chain-head/v1`), and three fields
that exist for the mechanism that is not built yet: `signature`, `signer`,
`external_ref`.

`CheckpointStore.verify()` compares the pinned hash with the event at that
sequence and re-verifies the chain. In the tamper test, a full rewrite passes
chain verification and fails checkpoint verification, which is the whole point of
having checkpoints.

**Honest status:** signing and off-box anchoring are not implemented. Until a
checkpoint is signed with a key that is not in this database and its digest is
stored somewhere else, an attacker with full write access to the file can rewrite
both the events and the checkpoints. Phase 0 builds the rows, the verification
and the fields; it does not claim the guarantee.

## Secret hygiene

`EventLedger.append` refuses a payload that looks like it carries a credential,
and the append fails with `SecretInPayload` naming the paths. Refusing rather
than redacting is deliberate: a redacted credential in an audit log is a lie
about what happened, and the caller has a bug worth fixing.

Detection has two parts: an anchored key-name pattern (`api_key`, `token`,
`*_token`, `password`, `secret`, `authorization`, `private_key`, `cookie`, ...)
and value patterns for common credential shapes (`sk-`, `ghp_`, `AIza`, bearer
tokens, private key blocks). Lookalike keys such as `token_budget` or
`key_count` are allowed.

The ledger also never stores a tool's output body. `action.completed` records the
output *keys*, the duration, the status and the receipt id. The output itself
lives in the receipts table, redacted on write.
