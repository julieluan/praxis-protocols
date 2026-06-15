# PROT-001 — Agent Identity Protocol (AIP)

**Status:** Draft v0.1
**Editor:** Praxis project
**Date:** 2026-06

## 1. Problem

Every other protocol in this suite — delegation, audit, reversibility,
federation — answers the question "who did what" only as well as it can
answer "who is this agent?" The 2026 ecosystem has no standard answer.

- OpenClaw identifies an agent by the Unix process running on the user's box.
  This means any process on that box can impersonate the user's agent.
- Hermes identifies agents by an internal UUID that has no chain back to a
  real-world principal.
- The Claude Agent SDK identifies agents through Anthropic-issued API keys,
  which authenticate to Anthropic — not to the *other party* the agent is
  talking to.
- MCP's 2026-07 RC introduces OAuth Resource Server semantics for tool access,
  but does not specify how the agent itself proves it represents a particular
  human or organization.

The gap: **no portable, vendor-neutral way for agent A to convince agent B that
"I act on behalf of human X."**

## 2. Existing approaches and why they're insufficient

| Approach | Limitation |
|----------|------------|
| OAuth2 bearer tokens | Bound to a service, not to a human principal that can be re-presented across services. |
| W3C DIDs (Decentralized Identifiers) | Standardized but underdeployed for agents; require a resolver infrastructure. |
| mTLS client certs | Bind to machines, not to delegations from humans. |
| API keys | Authenticate the holder, not the principal the holder represents. |
| AIP (the academic paper) | Specifies verifiable delegation but leaves wire format and lifecycle open. |

## 3. AIP overview

AIP defines:

1. **Principal**: a human or organization. Has a long-lived **master key
   pair** (Ed25519). The public key is the principal's identity.
2. **Agent**: a software entity that acts on behalf of a principal. Has its
   own short-lived key pair.
3. **Delegation Certificate**: a signed assertion by the principal that "this
   agent's public key represents me, with scopes S, until time T."
4. **Presentation**: every agent-to-agent or agent-to-tool interaction MUST
   include a current valid certificate chain rooted at a principal's master
   key.

## 4. Wire format

A `Cert` is a JSON object:

```json
{
  "v": 1,
  "principal_pubkey": "ed25519:base64...",
  "agent_pubkey":     "ed25519:base64...",
  "issued_at":        1718500000,
  "valid_until":      1719500000,
  "scopes":           ["solve.*", "email.send.team@example.com"],
  "parent_cert":      null,
  "signature":        "ed25519:base64..."
}
```

- `v` — protocol version. This document specifies v = 1.
- `principal_pubkey` — Ed25519 public key of the human / org. SHOULD be
  long-lived and discoverable via a directory service (out of scope).
- `agent_pubkey` — Ed25519 public key of the agent. SHOULD be rotated
  frequently (per-session or daily).
- `scopes` — list of scope strings. Their meaning is defined by the
  capability protocol (PROT-002). AIP only carries the strings.
- `parent_cert` — `null` if signed directly by the principal master key;
  otherwise the full signature of a parent cert that itself authorizes
  re-delegation.
- `signature` — Ed25519 signature by the issuer key over the canonical
  serialization of all other fields.

Canonical serialization: JSON with sorted keys, no whitespace, UTF-8.

## 5. Operations

### 5.1 `Issue(master_key, agent_pubkey, scopes, valid_until) → Cert`

The principal's master key signs an agent's pubkey + scopes + expiry. Used
once per agent enrollment.

### 5.2 `Verify(cert, trusted_principal_pubkey, now) → bool`

For a cert directly signed by the principal, verify:
1. `signature` validates against `principal_pubkey` (which must equal
   `trusted_principal_pubkey`).
2. `issued_at <= now < valid_until`.

For a chained cert (`parent_cert` is not null), verify recursively:
1. Verify the parent cert is valid.
2. Verify this cert's scopes are a subset of the parent's (delegated authority
   cannot be widened — same rule as PROT-002).
3. Verify this cert's signature against the parent's `agent_pubkey`.

### 5.3 `Present(cert, message) → SignedMessage`

The agent signs an outgoing message with its agent secret key and attaches
the cert. The receiver runs `Verify` before processing.

## 6. Lifecycle

- **Issuance**: master key signs cert. Master key SHOULD be kept offline
  (paper, hardware token, threshold scheme).
- **Rotation**: agent keys SHOULD rotate at least daily. Old certs MAY remain
  valid until `valid_until` but new sessions SHOULD use fresh certs.
- **Revocation**: there is no online revocation list (intentionally — keeps
  the protocol stateless). To revoke immediately, issue a new cert with a
  short expiry. To revoke a stolen master key, fall back to out-of-band
  notification + a key-rotation cert format (PROT-001-v2, future work).

## 7. Security considerations

- **Master key compromise** = full identity takeover. Master keys MUST be
  kept offline. This protocol does not specify storage, but a sane default is
  passphrase-encrypted on disk + hardware token where possible.
- **Stolen agent secret key** = compromise lasting until the cert's
  `valid_until`. Keep `valid_until` short (hours to days).
- **Replay**: AIP itself does not prevent replay. Higher-level protocols MUST
  bind certs to fresh nonces (PROT-006 does this).
- **Quantum**: Ed25519 is not post-quantum. v2 SHOULD support hybrid schemes
  (Ed25519 + Dilithium).
- **Clock skew**: verifiers SHOULD allow a small (~60 s) skew on `valid_until`
  comparisons.

## 8. Reference implementation

`praxis/protocols/identity.py` (~220 lines). Uses real **Ed25519** via the
`cryptography` library (`cryptography>=42`). Pubkey-only verification — no
shared secrets. Public keys and signatures are wire-encoded as
`"ed25519:<hex>"` strings (32 bytes / 64 bytes raw underneath).

## 9. Interaction with other protocols

- **PROT-002 CDP** treats AIP scopes as the root capability set.
- **PROT-003 CAAP** records AIP-signed certs in every audit entry, so a third
  party can re-verify any historical decision against the principal's key.
- **PROT-006 FCP** uses one AIP identity per persona ("work-me", "personal-me").

## 10. Open questions

- Principal directory: where do you look up a stranger's master pubkey?
  (Likely answer: out of scope; use DNS, well-known URLs, social attestation.)
- Threshold issuance for organizational principals (m-of-n signatures).
- Hardware-backed agent keys (Secure Enclave, TPM).
