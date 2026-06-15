# Praxis Protocols

**Six draft protocols for the next layer of agent infrastructure** — agent
identity, capability delegation, cross-agent audit, reversibility, trained-state
portability, federated coordination. Each draft is RFC-shaped, ~600–1500 words,
and ships with a working reference implementation in pure Python using real
Ed25519 (via the `cryptography` library). Total reference implementation:
**1,304 lines, 80 ms end-to-end demo, zero shared secrets on the wire.**

| # | Protocol | What it fixes | Spec | Code |
|---|----------|---------------|------|------|
| PROT-001 | **Agent Identity** | OpenClaw/Hermes/Claude all identify agents differently and don't compose. Ed25519 cert chain: master → agent. | [`specs/001`](specs/001-agent-identity.md) | [`identity.py`](praxis/protocols/identity.py) |
| PROT-002 | **Capability Delegation** | MCP 2026-07 RC adds delegation chains but leaves attenuation underspecified. Provably-sound attenuation rule + cascading revocation. | [`specs/002`](specs/002-capability-delegation.md) | [`delegation.py`](praxis/protocols/delegation.py) |
| PROT-003 | **Cross-Agent Audit** | No portable, tamper-evident format that joins logs across cooperating agents. Ed25519-signed entry chain + shippable envelopes + cross-link field. | [`specs/003`](specs/003-cross-agent-audit.md) | [`audit.py`](praxis/protocols/audit.py) |
| PROT-004 | **Reversibility** | Agents take irreversible actions with no uniform way to surface that. Four classes (R0/R1/R2/R3) with worst-case composition. | [`specs/004`](specs/004-reversibility.md) | [`reversibility.py`](praxis/protocols/reversibility.py) |
| PROT-005 | **Trained-State Portability** | You trained an agent for 6 months; switching vendors loses it all. Signed JSON envelope, six standard state types, pubkey-only verification. | [`specs/005`](specs/005-trained-state-portability.md) | [`portability.py`](praxis/protocols/portability.py) |
| PROT-006 | **Federated Coordination** | One human has many personas; today's agents either conflate or fully disjoin them. Sibling personas under one principal, signed cross-persona messages, audit linkage. | [`specs/006`](specs/006-federated-coordination.md) | [`federation.py`](praxis/protocols/federation.py) |

**Read the writeup first:** [`WRITEUP.md`](WRITEUP.md) — the honest narrative
of how these six drafts came out of twelve framework versions, half of which
were architectural theater. Covers what's new vs. MCP 2026-07 and the AIP arXiv
draft, why protocol-layer matters more than framework-layer in 2026, and what
I'd tell another builder at this altitude.

## Run the demo

All six protocols composed in one end-to-end scenario — Alice's work persona
asks her personal persona for permission to share a trained-apprentice envelope
with Bob, with federated messaging, capability derivation, identity verification,
reversibility tagging, and four independent audit chains.

```bash
pip install cryptography
python3 -m praxis.protocols.demo_all
```

Expected: 12 steps pass in ~80 ms, including a tamper-detection test that
modifies an audit entry mid-chain and watches verification break at the exact
right line.

## What's new in these vs. existing work

| | Status | What's new |
|---|---|---|
| **MCP 2026-07 RC** | adds delegation chains | doesn't specify attenuation rule, revocation cascade, or embed issuer cert. **PROT-002 fills these.** |
| **AIP arXiv draft** | verifiable delegation across MCP/A2A | leaves wire format + lifecycle to implementers. **PROT-001 picks both.** |
| **Cross-agent audit** | no standards effort I can find | **PROT-003 is fresh.** |
| **Reversibility classes** | folklore in compliance | not formalised for agents. **PROT-004 is fresh.** |
| **Trained-state portability** | recurring user pain | no standards effort. **PROT-005 is fresh.** |
| **Federated personas** | obvious near-future need | undrafted. **PROT-006 is fresh.** |

Five-and-a-bit out of six aren't covered by current proposals. That window will
close within 12–18 months as Anthropic, Linux Foundation, and the AIP authors
fill the gaps. Right now it's open.

## Honest framing

These are drafts, not standards. I have not submitted them to any working
group; as an individual contributor, the realistic path to influence is
artifact-driven adoption, not direct submission. The plausible outcome is that
someone reading them — at Anthropic, Apollo, METR, Continue, Cursor, a hiring
committee — finds the altitude and the specific choices worth a conversation.

If you're hiring for AI safety, agent infrastructure, or protocol work —
[`WRITEUP.md`](WRITEUP.md) is how I think; the specs are what I'd write under
that worldview; the code is the test that the thinking actually composes.

---

## Background: the 12-version lab (Praxis framework)

The protocol drafts crystallised out of twelve incremental framework versions
called Praxis. Each ships a runnable demo + HTML report; about half of them
are now best understood as the laboratory in which the protocol layer became
visible. Full per-version narrative + honest self-audit:
[`WRITEUP.md`](WRITEUP.md) and [`praxis-architecture.html`](praxis-architecture.html).

| Version | What it adds | Demo |
|---------|--------------|------|
| v0.1   | Trust gate + skill registry + experience engine | `praxis.demo` |
| v0.2.1 | Governed self-improvement (rollback + grounded recovery) | `praxis.safety_demo` |
| v0.3   | Attenuated capability delegation (0/1000 violations) — **seed of PROT-002** | `praxis.multi_demo` |
| v0.4   | Multi-agent agency with isolation | `praxis.agency_demo` |
| v0.5   | Coordinator that learns to route from broker signals | `praxis.router_demo` |
| v0.6   | Fractal governor: guards the router itself | `praxis.router_governor_demo` |
| v0.7   | Signed canaries + Byzantine outlier rejection — **seed of PROT-003** | `praxis.trust_root_demo` |
| v0.8   | Real Claude as planner via `claude -p` subprocess | `praxis.claude_demo` |
| v0.9   | Apprentice distillation — local MLP learns from Claude | `praxis.apprentice_demo` |
| v0.10  | Praxis as an MCP server | `praxis.mcp_demo` |
| v0.11  | Signed-portable apprentice survives restarts — **seed of PROT-005** | `praxis.persist_demo` |
| v0.12  | QualityMonitor — shadow-validate the apprentice, auto-tighten on drift | `praxis.quality_demo` |

Pure-Python stdlib, offline-runnable (v0.1–v0.7), no LLM required for the
foundational versions:

```bash
python3 -m praxis.demo                    # v0.1   — trust gate end-to-end
python3 -m praxis.safety_demo             # v0.2.1 — governor catches reward hacking
python3 -m praxis.multi_demo              # v0.3   — delegation soundness (0/1000)
python3 -m praxis.trust_root_demo         # v0.7   — signed canaries + Byzantine ensemble
```

### Run with Claude (v0.8+)

Needs Claude Code installed and `claude login` finished. No API key, no
console.anthropic.com billing — your Pro/Max subscription pays.

```bash
python3 -m praxis.claude_demo
python3 -m praxis.apprentice_demo
```

### Plug Praxis into Claude Code as an MCP server (v0.10)

```bash
claude mcp add praxis -- python3 -m praxis.mcp_server
```

Persistent across sessions:

```bash
PRAXIS_APPRENTICE_STATE=~/.praxis/apprentice.json \
    claude mcp add praxis -- python3 -m praxis.mcp_server
```

## Sibling: claude-shield

[`claude-shield/`](claude-shield/) — the 678-line cut of v0.1's trust gate as a
standalone Claude Code `PreToolUse` hook with an HMAC-chained tamper-evident
audit log. Blocks SSH key reads, pipe-to-shell downloads, AWS credential reads,
`rm -rf /` and other patterns before they hit a real tool. About 80% redundant
with what Anthropic's native hooks/permissions cover; uniquely adds the
tamper-evident audit chain.

## Related research

- [`agent-research.html`](agent-research.html) — OpenClaw, Hermes, and the
  trajectory that motivated this work
- [`experience-learning.html`](experience-learning.html) — earlier notes on
  in-weights learning vs. memory-based personalisation
- [`praxis-architecture.html`](praxis-architecture.html) — full per-version
  design narrative (≈60 pages)

## License

MIT (intent — file not yet added).
