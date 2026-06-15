# PROT-006 — Federated Coordination Protocol (FCP)

**Status:** Draft v0.1
**Date:** 2026-06
**Depends on:** PROT-001 (Identity), PROT-002 (Capability), PROT-003 (Audit)

## 1. Problem

A single human increasingly has several personas — *work-me*,
*personal-me*, *parent-me*, *creative-me*. Each needs an agent. Today these
agents are either:

- **Conflated** (one Claude session sees all roles' context, leaking work
  data into personal context and vice versa), or
- **Disjoint** (separate accounts that cannot share even when they should —
  "my work agent knows my calendar but my personal one doesn't").

The right answer is a **federation**: persona-scoped agents that can ask one
another for specific, scoped context, with explicit origin tags and audit
that spans the federation.

The gap: **no spec for how persona agents identify themselves, scope their
requests, log the exchange across boundaries, and recover from mistakes.**

## 2. Existing approaches and why they're insufficient

| Approach | Limitation |
|----------|------------|
| Multiple Claude accounts | No cross-account agent communication. |
| Shared MCP servers | Mix all contexts into one namespace. |
| A2A protocols (drafts) | Focus on tool-to-tool delegation, not persona separation within one human. |
| "Switcher" UIs | Manual; no agent-to-agent semantics. |

## 3. FCP overview

A **Persona** is an agent (PROT-001 identity) that represents the human in a
specific context. Personas are **siblings** under one principal: they share a
master key but have distinct agent keypairs and capability sets.

A **Federation** is a set of personas that have mutually accepted one
another. They share:

1. A principal master pubkey (so each can verify the other's certs).
2. A protocol-defined message format.
3. An aggregated PROT-003 audit chain (each persona's chain is independent,
   linked at every cross-persona message via PROT-003 § 7).

## 4. Message format

```json
{
  "v":          1,
  "msg_id":     "msg_01HZAB...",
  "from":       "hmac256:...",                  // PROT-001 sender agent pubkey
  "to":         "hmac256:...",                  // recipient agent pubkey
  "in_reply_to":"msg_01HZAA..." | null,
  "kind":       "context_request" | "context_response" |
                "delegation_request" | "delegation_grant" |
                "notice" | "undo_request",
  "body":       { /* kind-specific */ },
  "context_tags": ["work", "engineering", "project:platform"],
  "capability": "cap_01HZAC..." | null,         // PROT-002 if action-requesting
  "audit_link": {                               // PROT-003 § 7 link
    "envelope_head_sig": "..."
  },
  "sender_cert":{ /* PROT-001 */ },
  "signature":  "..."
}
```

### 4.1 `kind` semantics

| kind                | body |
|---------------------|------|
| `context_request`   | `{ "topic": str, "scope": [...], "freshness_sec": int }` |
| `context_response`  | `{ "in_reply_to_topic": str, "content": ..., "confidence": float, "redactions": [...] }` |
| `delegation_request`| `{ "tool": str, "args": {...}, "rationale": str }` — sender asks recipient to ALLOW or PERFORM. |
| `delegation_grant`  | `{ "capability": <PROT-002 token> }` — recipient grants a scoped child cap. |
| `notice`            | `{ "text": str }` — fire-and-forget. |
| `undo_request`      | `{ "undo_handle": str }` — PROT-004 invocation across personas. |

## 5. Origin tagging (the core invariant)

A persona MUST attach `context_tags` to every outgoing message identifying the
*originating* context, NOT the sending persona. Example: my work-me asks
personal-me for my dentist's address; the message is tagged `["personal",
"health"]`, not `["work"]`, because the *requested data's* domain is personal.

The receiving persona uses tags to:
1. Filter what to disclose (`personal/health` data is shareable to work-me
   only under explicit human pre-consent).
2. Annotate its PROT-003 entry so a third-party auditor can later see "data
   classified as health was shared with the work persona at time T."

## 6. Operations

### 6.1 `request_context(self_persona, target_persona, topic, scope) → response | denial`

1. self_persona signs a `context_request` with its agent key.
2. Recipient verifies sender_cert (PROT-001), checks pre-consent rules,
   replies with `context_response` or a denial.

### 6.2 `delegate(self_persona, target_persona, child_scope) → granted_capability | denial`

Recipient may derive a PROT-002 capability scoped to the requested child
scope, sign it, return it.

### 6.3 `notify(self_persona, target_persona, text)`

One-way log to the recipient. Always succeeds (best effort).

## 7. Audit linkage

Every cross-persona message creates one entry in the sender's PROT-003 chain
(`action: "message"`, `decision: "allow|deny"`) and one in the recipient's.
Each entry's `links` field carries the other persona's most recent envelope
head sig (PROT-003 § 7). The two chains are independent on disk but joined
at every message timestamp by an auditor.

## 8. Security considerations

- **Sibling impersonation**: a malicious peer cannot forge a sibling persona
  because each persona's master key is the same; an impersonator without the
  master cannot sign a valid PROT-001 cert.
- **Tag manipulation**: tags are part of the signed body, so a relay cannot
  rewrite them. Receivers MUST refuse messages whose tags are missing.
- **Privacy bleed**: even with tags, an information-flow analysis is needed
  to ensure work-me cannot learn personal data by inference. Out of scope.

## 9. Reference implementation

`praxis/protocols/federation.py` (~170 lines). Real Ed25519 message
signatures; recipients verify with pubkey alone. Composes PROT-001 +
PROT-002 + PROT-003 directly.

## 10. Open questions

- Pre-consent rule language (what data may auto-flow vs. require approval).
- Federation directory: how a persona discovers its siblings.
- Multi-principal federation (two humans' agents talking under a joint
  context like "the household").
