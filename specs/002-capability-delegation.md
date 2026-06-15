# PROT-002 — Capability Delegation Protocol (CDP)

**Status:** Draft v0.1
**Date:** 2026-06
**Depends on:** PROT-001 (Agent Identity)

## 1. Problem

PROT-001 says *who* an agent is. CDP says *what* it can do, and how that
authority flows across agent-to-agent handoffs without unbounded amplification.

The 2026-07 MCP RC adds delegation-chain language but leaves crucial things
underspecified:

- How does a child capability's *scope* relate to the parent's? (Are wider
  children allowed if a parent agrees? Most implementations get this wrong.)
- How is *revocation* handled? Lazy? Eager? Cascading?
- What is the *wire format* for a capability presented to a third-party tool
  server?

CDP answers these.

## 2. Existing approaches and why they're insufficient

| Approach | Limitation |
|----------|------------|
| OAuth2 scopes | Flat list of strings; no attenuation rules; revocation is service-internal. |
| Macaroons | Strong attenuation, but only the issuer can mint; no clean re-delegation. |
| SPIFFE / SPIRE | Identity-only; doesn't carry per-call scope. |
| MCP 2026-07 | Has scope, but does not specify attenuation semantics or revocation cascade. |
| OpenClaw plugins | No scope, no attenuation — root cause of the ClawHavoc supply-chain attack. |

## 3. Capability token

```json
{
  "v": 1,
  "id":           "cap_01HZAB...",
  "tool":         "fs.read",
  "arg_match":    {"path": "/proj/notes.md"},
  "ttl":          120.0,
  "issued_at":    1718500000.5,
  "agent":        "hmac256:abcd...",
  "parent_id":    "cap_01HZAA...",
  "issuer_cert":  { /* PROT-001 Cert */ },
  "signature":    "..."
}
```

- `tool` — glob over a namespaced tool name (`fs.*`, `solve.task`, `net.smtp`).
- `arg_match` — per-argument glob constraints. All must match for the call to
  be authorized.
- `ttl` — seconds the token is valid from `issued_at`.
- `agent` — the agent pubkey (from PROT-001) the token is bound to. The token
  only authorizes calls made *by* this agent.
- `parent_id` — `null` if rooted at the principal; otherwise the id of the
  capability this one was derived from.
- `issuer_cert` — the PROT-001 cert proving the issuer was allowed to sign
  this token.
- `signature` — issuer's signature over the canonical serialization.

## 4. Attenuation rule (the core invariant)

A child capability is **sound** iff every (tool, args) pair the child
authorizes is also authorized by its parent.

This document specifies a **provably-sound sufficient condition**:

- `child.tool == parent.tool`, **or** `child.tool` is a literal (no `*`, `?`,
  `[`) and `fnmatch(child.tool, parent.tool)`.
- For every key in `parent.arg_match`, `child.arg_match` MUST also contain
  that key, with a value that is either equal to the parent's or a literal
  that matches the parent's pattern. Child MAY add new arg restrictions.
- `child.ttl + (child.issued_at - parent.issued_at) <= parent.ttl`.
- `child.agent` MAY differ from `parent.agent` (this is how delegation across
  agents works); the issuer cert chain MUST authorize it.

This condition rejects some semantically-sound widenings (e.g.
`fs.*` → `fs.read.*`) but it never accepts an unsound one. Implementations
MAY relax to broader rules if they include their own soundness proof.

## 5. Operations

### 5.1 `issue(principal_master_sk, scope) → Capability`

Root issuance. Signed directly by the principal.

### 5.2 `derive(parent, agent_sk_of_parent_holder, child_spec) → Capability`

Re-delegation. Must satisfy the attenuation rule. Signed by the parent's
holder.

### 5.3 `check(call, capability_set, agent_id) → Decision`

Given a call (tool + args) made by `agent_id`, the broker iterates capabilities
bound to that agent and returns the first that authorizes it. Returns
`(allow, capability_id)` or `(deny, reason)`.

### 5.4 `revoke(id)`

Marks a capability and all its descendants as revoked. The broker MUST refuse
any subsequent `check` that would have matched a revoked capability. Cascade
is immediate.

## 6. Wire envelope (over MCP / HTTP)

A capability is presented in the `X-Praxis-Capability` header as a
base64-encoded JSON token. The receiving tool server MUST:

1. Decode and validate the signature against the embedded `issuer_cert`.
2. Verify the `issuer_cert` chain back to the principal (PROT-001 verify).
3. Match the call against `tool` + `arg_match`.
4. Reject if any step fails. Log the rejection reason to PROT-003 audit.

## 7. Security considerations

- **Token theft**: a stolen token is usable until `ttl` expires or it is
  revoked. Keep `ttl` short (seconds to minutes).
- **Confused deputy**: the `agent` field binds the token to the calling agent,
  preventing one agent from using another's capabilities even if it can read
  the token.
- **Audit linkage**: every `check` MUST emit a PROT-003 entry that includes
  the capability id, so a third party can later trace which authority a
  specific call ran under.
- **Revocation propagation**: in a distributed deployment, revocations must
  propagate quickly. Spec recommends gossiping revocations on a fan-out
  topology with a 5-second target propagation; out of scope here.

## 8. Reference implementation

`praxis/protocols/delegation.py` (~210 lines). Composes with PROT-001 via the
embedded `issuer_cert`. All signatures are real Ed25519; `Broker.install()`
verifies tokens using only the trusted principal's public key (passed in by
the caller from out-of-band knowledge). Derived from Praxis v0.3
`capability.py` with the wire format hardened, issuer cert embedded, and
secret-key tables eliminated.

## 9. Open questions

- Negative scopes ("everything except `fs.write`"). Currently not supported;
  the attenuation invariant becomes harder to prove.
- Time-of-use vs. time-of-grant arg evaluation (file path that resolves
  symlinks differently at the moment of the call).
- Cross-tool argument cohesion (capability for "send email to X" should it
  also imply "subject must not contain Y"?).
