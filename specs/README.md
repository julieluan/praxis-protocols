# Praxis Agent Protocols — A Draft Suite

> Six protocol drafts for the next generation of agent interoperability.
> Reference implementations live in `praxis/protocols/`; an end-to-end
> integration demo lives in `praxis/protocols/demo_all.py`.

## Why protocols and not another framework

The dominant agent systems of 2026 — OpenClaw (security disaster), Hermes
(memory-based learning), Anthropic's Claude Agent SDK + MCP — are each picking
a slightly different *architecture*. They are not yet converging on the *wire
formats* that would let them cooperate.

Two observations drive this draft suite:

1. **The 2026-07 MCP spec roadmap explicitly opens a delegation-chain slot**
   but does not yet specify how identity, scope, audit, or revocation work
   across vendors. This is the natural window to propose drafts.
2. **The protocols matter more than the architectures.** Architectures
   compete within a protocol. Whoever defines the protocol shapes what
   architectures are possible. (TCP/IP beat VAX; HTTP beat WebObjects; OAuth
   beat every clever per-app auth scheme.)

## The six protocols

| # | Draft | What it answers |
|---|---|---|
| [PROT-001](001-agent-identity.md)            | **Agent Identity (AIP)**          | "Whose agent is this?" — agents present a chain-of-trust certificate proving they represent a specific human or organization. |
| [PROT-002](002-capability-delegation.md)     | **Capability Delegation (CDP)**   | "What is this agent allowed to do, and who said so?" — strictly-attenuated capability tokens, revocable, with a derivation tree. |
| [PROT-003](003-cross-agent-audit.md)         | **Cross-Agent Audit (CAAP)**      | "Can a third party reconstruct who did what under whose authority?" — HMAC-chained, exportable audit envelopes. |
| [PROT-004](004-reversibility.md)             | **Reversibility (RP)**            | "If this turns out wrong, can it be undone?" — every action declares a reversibility class; compositions inherit worst-case. |
| [PROT-005](005-trained-state-portability.md) | **Trained State Portability (TSP)** | "Can I take my agent's learned state to a different vendor?" — signed envelope format for LoRA / RAG / skill libraries / weight deltas. |
| [PROT-006](006-federated-coordination.md)    | **Federated Coordination (FCP)**  | "How do my work-agent and personal-agent talk without contaminating each other?" — composes AIP + CDP + CAAP with explicit origin tagging. |

## Layering

```
                          ┌─────────────────────────────────┐
                          │  PROT-006 Federated Coordination │
                          └────────┬─────────────────────────┘
                                   │ composes
            ┌──────────────────────┼───────────────────────────┐
            ▼                      ▼                           ▼
  ┌─────────────────┐   ┌──────────────────────┐   ┌────────────────────┐
  │ PROT-001        │   │ PROT-002             │   │ PROT-003           │
  │ Agent Identity  │──▶│ Capability Delegation│──▶│ Cross-Agent Audit  │
  └─────────────────┘   └──────────────────────┘   └────────────────────┘
            │                      │                           │
            └──────────────────────┴───────────────────────────┘
                                   │
                          ┌────────▼─────────┐    ┌──────────────────┐
                          │ PROT-004         │    │ PROT-005         │
                          │ Reversibility    │    │ Trained State    │
                          │                  │    │ Portability      │
                          └──────────────────┘    └──────────────────┘
```

AIP is the root: an identity is what every other protocol attributes things to.
CDP attaches scope to identity. CAAP records what identities did under what
scopes. RP annotates actions with how they can be undone. TSP is independent —
it lets trained state move across vendors but uses AIP signatures to attest
provenance. FCP composes all of them for multi-agent coordination.

## Crypto

Every spec uses **Ed25519** signatures in the normative text. The reference
implementations now use **real Ed25519 via the `cryptography` library** —
public-key-only verification, no shared secrets anywhere on the wire. The
demo (`praxis/protocols/demo_all.py`) verifies every signature using only
pubkeys that were exchanged out-of-band, exactly as the specs require.

Install:

```bash
pip install cryptography
```

For post-quantum readiness, future spec versions SHOULD support hybrid
schemes (Ed25519 + Dilithium); see PROT-001 § 7.

## Status

These are **drafts**, not standards. They have not been submitted to any
standards body. They are intended to:

1. Demonstrate that the six interop problems can be solved with concrete,
   composable, small specifications.
2. Serve as a reference for anyone (including the MCP and AIP working groups)
   building toward the same goals.
3. Be forked, refined, and superseded by better drafts.

The reference implementations are deliberately small (~150-250 lines each) so
the spec, not the code, is the point. Total reference implementation:
~1500 lines pure Python stdlib.

## Reading order

If you're new to this: start with the [overview](#the-six-protocols) above,
then read PROT-001 and PROT-002 (they're the foundation). Then jump straight
to [`praxis/protocols/demo_all.py`](../praxis/protocols/demo_all.py) — it
shows all six protocols active in one ~200-line scenario.

If you're from a standards body: skim every spec's "Existing approaches" and
"Security considerations" sections. The reference implementations are
illustrative; the wire formats are the contribution.

If you're hiring: this is the artifact. The 12-version Praxis framework that
preceded it is in `../praxis/` — read it as the laboratory in which these
six drafts crystallized.
