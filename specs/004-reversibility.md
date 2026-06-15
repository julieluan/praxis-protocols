# PROT-004 — Reversibility Protocol (RP)

**Status:** Draft v0.1
**Date:** 2026-06
**Depends on:** PROT-003 (Audit)

## 1. Problem

Agents act in the world. Some actions are easy to undo; some are impossible.
There is no shared vocabulary today for an agent to *declare* which kind of
action it is about to take, or for a composing agent to reason about whether
an end-to-end workflow is fully reversible.

The legal and compliance layers (GDPR right-to-erasure, financial
clawback rights, medical record correction) increasingly assume that
software-mediated actions are reversible. Real agent systems often surprise
their operators because nothing in the stack flagged that the destination
write would, in fact, be permanent.

The gap: **no standard reversibility class annotation that composes through
multi-step agent workflows.**

## 2. Existing approaches and why they're insufficient

| Approach | Limitation |
|----------|------------|
| HTTP idempotency keys | Only handles retry, not undo. |
| Database transactions | Per-system, don't span the agent boundary. |
| "Are you sure?" prompts | Defer to the human; don't compose. |
| Git-style snapshots | Useful for filesystems; agents act on many other surfaces. |

## 3. RP overview

RP defines four reversibility classes. Every action an agent declares MUST
carry one:

| class | meaning | example |
|-------|---------|---------|
| **R0 — Trivial**     | Agent can revert from its own state. | Local variable update, in-memory cache write. |
| **R1 — Mediated**    | Target system supports undo; agent has a token to invoke it. | Gmail "Undo send" within 30 s; DB tx not yet committed; S3 object versioning. |
| **R2 — Logged**      | Action is irreversible at the target, but enough information is logged that a human + auxiliary systems could reconstruct it. | File overwrite (logged with old SHA + size); email sent (logged with recipient + body hash). |
| **R3 — Irreversible**| Action cannot be undone by the agent or any party it knows. | Money wired via SWIFT; physical machine action; deletion from a system without backup. |

## 4. Annotation format

Every action emitted to PROT-003 audit MUST carry a `reversibility` field
with:

```json
{
  "class":         "R1",
  "undo_handle":   "imap:msgid:<...>" | null,
  "undo_deadline": 1718500030.0    | null,
  "logged_payload":null              // R2: SHA-256 of the irreversible bytes
}
```

- `class` — one of `R0`, `R1`, `R2`, `R3`.
- `undo_handle` — opaque token the agent can present to PROT-004 § 5 `undo`
  to actually revert. Required for `R1`; absent for others.
- `undo_deadline` — Unix timestamp after which `undo_handle` is no longer
  honored. Required for `R1`.
- `logged_payload` — SHA-256 hash of the bytes that were irreversibly written,
  for `R2`. Used by reconstruction tooling to verify a candidate backup.

## 5. Operations

### 5.1 `annotate(action_call) → AnnotatedAction`

Convenience wrapper. Tool servers declare their reversibility class once;
agents query the server at call time.

### 5.2 `undo(undo_handle) → success | reason`

Best-effort revert. The agent presenting the handle MUST hold a PROT-002
capability that authorizes the *original* action (proves it didn't steal the
handle from another agent). Logged to PROT-003.

## 6. Composition rule (the core invariant)

For a workflow composed of actions `[a_1, a_2, ..., a_n]`, the *workflow
reversibility class* is the **worst** class among the actions:

```
class(workflow) = max(class(a_i))  with R0 < R1 < R2 < R3
```

This means: ONE irreversible step in a chain makes the whole chain
irreversible. Agents MUST surface this to the human BEFORE the first
irreversible step is executed. A "soft" workflow becomes "hard" only at the
moment of R3 commission.

## 7. Implementation in agent frameworks

A conforming framework SHOULD:

1. Tag every tool with its baseline reversibility class.
2. Inspect call args; if args narrow the class (e.g. `delete` on a versioned
   bucket → R1 instead of R3), compute the actual class.
3. Aggregate workflow class as actions chain.
4. Before any R3 action, require explicit human confirmation in addition to
   capability check.
5. Maintain an `undo_handle` registry per agent and expose `agent.undo(seq)`
   pointing back into PROT-003 audit entries.

## 8. Security considerations

- **Stolen `undo_handle`**: only the holder of a matching PROT-002 capability
  can call `undo`. Stealing the handle alone is insufficient.
- **Late undo**: `undo_deadline` is mandatory for R1; respecting it is the
  target system's responsibility.
- **R2 reconstruction privacy**: `logged_payload` is a hash, not the bytes.
  Reconstruction requires an out-of-band backup; the hash only verifies a
  candidate.
- **False R1 labels**: an attacker tool server could lie about its
  reversibility class. Mitigation: trust labels only from signed tool servers
  (PROT-002 issuer_cert chain).

## 9. Reference implementation

`praxis/protocols/reversibility.py` (~120 lines).

## 10. Open questions

- Probabilistic classes for distributed systems (R1 with 99.9% success).
- Cost-of-undo as a separate dimension (some R1 undos are expensive; some R3
  reconstructions are cheap with offline backups).
- Cross-tool compensating actions ("delete sent email" → "send retraction").
