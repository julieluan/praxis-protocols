# PROT-003 — Cross-Agent Audit Protocol (CAAP)

**Status:** Draft v0.1
**Date:** 2026-06
**Depends on:** PROT-001 (Identity), PROT-002 (Capability)

## 1. Problem

The most asked-after invariant of a deployed agent system is also the
least-served: "can I, weeks later, reconstruct exactly what happened, why it
happened, and under whose authority?"

Today:

- OpenClaw logs to a local SQLite file. Editable in-place; not signed; vanishes
  when the host is wiped.
- Hermes ships a structured audit trail, but it is **per-agent**. There's no
  way to reconcile actions across agents that talked to each other.
- Claude Code stores transcripts in `~/.claude/`. Useful for debugging, not
  designed for forensics or compliance.
- MCP carries no audit semantics at all — each server logs how it likes.

The gap: **no portable, tamper-evident format that lets a third party
reconstruct who-did-what across multiple cooperating agents.**

## 2. Existing approaches and why they're insufficient

| Approach | Limitation |
|----------|------------|
| Per-system structured logs | Format varies; cross-system join is heuristic. |
| Blockchain notarization | Massive overkill, slow, expensive, public. |
| Append-only Kafka topics | No per-entry signature; whole partition can be replaced. |
| Compliance vendor SaaS | Vendor lock-in; sensitive data leaves your network. |

## 3. CAAP overview

CAAP standardizes:

1. **Entry format** — one JSON object per logged action. Required fields are
   spec-fixed; vendors MAY add namespaced extensions.
2. **Chain** — each entry's signature covers the previous entry's signature
   plus the current entry's content. Any past modification breaks every
   subsequent signature.
3. **Envelope** — a signed snapshot of a contiguous slice of the chain that
   can be shipped to a third-party auditor.
4. **Cross-agent linking** — when agent A's action triggered agent B's
   action, B's entry includes A's most recent envelope head, so an auditor
   can stitch the timelines.

## 4. Entry format

```json
{
  "v": 1,
  "ts":          1718500001.234,
  "agent":       "hmac256:...",                  // PROT-001 agent pubkey
  "principal":   "hmac256:...",                  // PROT-001 principal pubkey
  "action":      "tool_call",                    // see § 4.1
  "details":     { /* action-specific */ },
  "capability":  "cap_01HZAA...",                // PROT-002 if applicable
  "decision":    "allow" | "deny" | "noop",
  "reason":      "human-readable",
  "links":       [{"agent": "...", "envelope_head_sig": "..."}],
  "prev_sig":    "...",                          // chain backlink
  "sig":         "..."                           // HMAC(secret, prev_sig + canonical(entry without sig))
}
```

### 4.1 Standard `action` values

| value | when emitted |
|-------|--------------|
| `tool_call`        | Agent attempted to call a tool (allowed or denied). |
| `capability_issue` | A new PROT-002 capability was issued. |
| `capability_derive`| A child capability was derived. |
| `capability_revoke`| A capability was revoked (with cascade count in details). |
| `cert_issue`       | A new PROT-001 cert was issued. |
| `state_export`     | PROT-005 trained-state envelope was exported. |
| `undo`             | PROT-004 reversal was performed. |
| `message`          | PROT-006 federated message was sent or received. |

Vendor-specific action values MUST be prefixed: `vendor:openclaw.skill_load`.

## 5. Chain semantics

`sig = Ed25519_sign(agent_secret_key, prev_sig ‖ canonical(entry_without_sig))`.
Wire-encoded as `"ed25519:<hex>"`.

Genesis: `prev_sig = "ed25519:" + "0" * 128`.

Verification: any third party with the agent's Ed25519 public key walks the
chain forward, recomputes each expected canonical-bytes input, and calls
`Ed25519_verify`. First mismatch reports the exact line. Implementations
MUST stop at the first break (do not "skip and continue" — the post-break
content is untrustworthy).

## 6. Envelope

An **envelope** is a signed range of the chain, designed to be shipped to
auditors:

```json
{
  "v": 1,
  "agent":       "hmac256:...",
  "head_ts":     1718500900.0,
  "first_seq":   1023,
  "last_seq":    1287,
  "first_sig":   "...",            // sig of first entry in range
  "last_sig":    "...",            // sig of last entry in range
  "merkle_root": "...",            // SHA-256 over the sequence of entry sigs
  "issuer_cert": { /* PROT-001 */ },
  "envelope_sig":"..."             // signs the above with agent key
}
```

The Merkle root lets an auditor request individual entries and verify them
without the agent re-shipping the whole log.

## 7. Cross-agent linking

When agent A's decision causes agent B to act:

1. B requests A's current envelope head signature.
2. B includes `{agent: A.id, envelope_head_sig: <sig>}` in the `links` field
   of its triggered entry.
3. A reconciling auditor: walking B's chain finds the link; fetches A's
   envelope; verifies A's envelope; finds A's entry whose sig equals the
   linked head; the two chains are now joined at that timestamp.

This is acyclic by construction (links point backward in real time).

## 8. Security considerations

- **Secret key compromise** = future entries can be forged. Old entries
  cannot be retroactively forged because each sig binds to specific prior
  bytes. Key rotation is straightforward (start a new chain; the old chain
  is finalized by the last entry's sig).
- **Log truncation** = removing the *tail* breaks no signatures. CAAP cannot
  prove a chain has not been truncated at the end. Implementations MUST emit
  periodic "heartbeat" entries so an auditor can detect long silences.
- **Privacy** = entries may contain PII. Envelope-level encryption (out of
  scope) is needed for cross-org sharing.

## 9. Reference implementation

`praxis/protocols/audit.py` (~175 lines). Real Ed25519 signatures via the
`cryptography` library. Lineage: extends Praxis v0.7 `SignedCanary` chain
primitive and claude-shield's audit chain with the entry format, envelope,
and cross-link semantics specified here, plus the upgrade to public-key
signatures so third-party verification needs no shared secret.

## 10. Open questions

- Standard schemas for `details` per action type.
- Selective disclosure (zero-knowledge envelopes for sensitive audits).
- Compaction (squashing a chain prefix into a single signed checkpoint).
