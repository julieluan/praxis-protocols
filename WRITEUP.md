# Twelve agent frameworks. Six protocol drafts. One lesson.

*A working note on what's worth building in agent infrastructure in 2026,
written from the wrong direction first.*

---

## TL;DR

I spent several weeks building twelve incremental versions of an agent safety
framework called Praxis. About half of it was theater — architectural patterns
elegantly solving problems that don't yet exist at production scale. The work
that *actually* matters fit into six small protocol drafts that I wrote in the
last week, with real Ed25519 reference implementations totalling 1,304 lines of
Python.

The lesson: **in a category where the protocols aren't fixed yet, building
another framework is the wrong altitude.** Architecture is local. Protocol is
global. Whoever defines the protocol shapes what architectures are allowed.
And right now, in mid-2026, agent protocols are wide open — MCP is a 2025
donation to the Linux Foundation, AIP is an arXiv draft, agent identity has no
consensus, and trained-state portability across vendors does not exist.

If you are building a twelfth agent framework today, you are building it for
whoever defines the eleventh agent protocol. That person may be at Anthropic;
it may be a working group; it may be you. But it is almost certainly not the
person writing yet another wrapper around Claude Code.

This is the story of taking the long way around to that conclusion, and what
fell out the other side.

---

## Why I started: OpenClaw, Hermes, and the question of what's next

By early 2026 two open-source agents had established the prosumer category.
**OpenClaw** (Peter Steinberger, viral November 2025 onward) gave AI *hands* —
it lived inside your iMessage / WhatsApp / Slack, ran shell commands, read
files, controlled smart-home gear. It was the first agent most people had ever
seen do real work in their real channels. Its 100,000+ GitHub stars came with
the *ClawHavoc* supply-chain campaign — hundreds of poisoned skills published
to its marketplace — and an exposed-instance count that peaked in the tens of
thousands.

**Hermes** (Nous Research, February 2026) responded with something subtler:
"the agent that grows with you." Persistent memory, a skills system that the
agent itself wrote, multi-platform messaging gateway. Hermes overtook OpenClaw
on OpenRouter's global rankings in May 2026 by being *the same idea, with
continuity bolted on*. Users walked over because OpenClaw's agent forgot them
every session and Hermes's didn't.

The trajectory was:

```
ChatGPT (2022)      "AI can think."          Solves: I have nobody to ask.
OpenClaw (2025)     "AI has hands."          Solves: AI can think but can't act.
Hermes (2026)       "AI has memory."         Solves: It forgot who I am.
???     (2026-27)   "AI is an extension of me."   Solves: I am too small.
```

That fourth line is what every serious agent person I know is staring at.

So I sat down to build it.

---

## What I built first: twelve versions of a framework

I called it Praxis — *learning by doing*. The plan was simple: each version
would attack one named architectural gap that OpenClaw and Hermes had left
open. Pure Python stdlib, offline-runnable, every version with a working demo
and an HTML report. I would self-critique between versions and let the
critiques drive the next layer.

The twelve versions, briefly:

1. **v0.1 — Trust gate.** Capability tokens + HMAC-signed skill registry +
   malicious-pattern scanner. Blocked the *ClawHavoc* attack pattern in the
   first demo.
2. **v0.2.1 — Governed self-improvement.** An online experience engine that
   distilled verified successes into a from-scratch autoregressive MLP, with
   a learning *governor* that snapshotted weights, rolled back on regression,
   and recovered from a grounded set.
3. **v0.3 — Attenuated delegation.** Capability tokens whose children must
   be a provably-sound subset of the parent. Property test: 0/1000 violations
   on randomly generated parent/child pairs.
4. **v0.4 — Agency isolation.** Multiple specialist sub-agents, each with an
   independent ExperienceEngine, Governor, and capability token. Partial
   compromise (a poisoned verifier in one specialist) contained vs. a
   monolithic baseline: agency held the uncompromised kinds at 0pp drop while
   the monolith leaked 12pp.
5. **v0.5 — Learned routing.** Coordinator that learns from the broker's
   ALLOW/DENY signal to route tasks to specialists. From zero, achieved 80%
   on-diagonal routing.
6. **v0.6 — Router governor.** The same governor pattern from v0.2.1, applied
   one level up to guard the router under a simulated trust-layer compromise.
   Routing accuracy held at 91% under attack vs. 45% ungoverned.
7. **v0.7 — Signed-canary ensemble.** HMAC-signed canaries from independent
   auditors, with Byzantine-style outlier rejection. Detected three of four
   attack scenarios; named the fourth (all keys stolen) as the honest limit.
8. **v0.8 — Real Claude.** Swapped the mock reasoner for `claude -p`
   subprocess calls. Showed that Claude itself refuses textbook prompt
   injections, and that even if it didn't, v0.1's trust gate would.
9. **v0.9 — Apprentice distillation.** A from-scratch softmax MLP that learns
   to imitate Claude's tool choices online, defers to Claude when uncertain.
   28% of calls handled locally on the first canned stream; 100% accuracy on
   the apprentice's confident picks.
10. **v0.10 — MCP server.** Praxis primitives exposed as MCP tools over
    stdio JSON-RPC. `claude mcp add praxis` becomes a one-liner.
11. **v0.11 — Persistence.** Apprentice weights, signed with HMAC, persisted
    across process restarts and portable across machines.
12. **v0.12 — Quality monitor.** Shadow-validate the apprentice against the
    teacher at a 20% rate; auto-raise the confidence threshold on drift.

Each layer worked. Each demo ran in well under a minute. The architecture HTML
is sixty pages long.

About halfway through v0.7 I noticed the smell.

---

## When I noticed it was theater

The smell was something like this: I was solving problems with care and rigor,
but they were problems that *do not exist at production scale yet*.

- v0.2 governor: nobody actually fine-tunes agents in the loop. Closed-weight
  models can't be LoRA'd; open-weight fine-tuning needs GPUs nobody has on
  their laptop. So my governor was guarding a learning loop that no real
  agent runs.
- v0.4 agency: real users don't have multiple specialist sub-agents with
  isolated memories. They have one Claude session. Containing a "partial
  compromise" across specialists assumes specialists exist.
- v0.7 Byzantine ensemble of signed canaries: this is the kind of thing that
  matters for federated audit infrastructures in 2030. It is not the thing
  someone with a Claude Pro subscription needs Tuesday afternoon.

The pattern was: I had built a beautiful laboratory inside a single Python
process. None of it was wrong. Almost none of it would change what anyone's
agent actually did.

A friend pushed back on me directly: *what's the point?* I tried to defend
the work — educational, speculative, demonstrates depth. He kept pushing. I
caved.

The actual answer was: the only piece of that lab worth keeping for a real
user was v0.1 (trust gate), v0.9 (apprentice), and v0.10 (MCP server). The
other nine versions were architecture practice. Real, careful, well-executed
architecture practice. About problems that no agent in production has yet.

So I cut a sibling repo, called it `claude-shield`, in 678 lines. It was
v0.1 distilled into a single MCP `PreToolUse` hook with a signed audit log.
It worked. It blocked SSH key reads, pipe-to-shell downloads, `rm -rf /`,
and AWS credential reads, before any of them hit a real tool.

Then my friend pushed back again: *Claude Code already has hooks, permission
prompts, allowedTools. Your shield duplicates 80% of what Anthropic ships
natively.* And he was right. The defaults in `~/.claude/settings.json`
already cover most of the patterns my shield was matching against. The
*only* thing my shield uniquely added was an HMAC-chained tamper-evident
audit log, which is useful for compliance, but not a category-defining
product.

I had spent six weeks building. I now had two artifacts: a twelve-version
framework that was mostly theater, and a 678-line tool that was 80%
redundant with what Anthropic was about to ship.

The third pushback landed: *you keep building at the wrong altitude. The
real bottleneck is not architecture, it's protocol.*

That one I couldn't dismiss.

---

## Architecture is local. Protocol is global.

Here is the historical pattern, compressed:

| Wave | Winner | Loser |
|------|--------|-------|
| Internet | TCP/IP (protocol) | VAX, Sun architecture |
| Web | HTTP / HTML (protocol) | NeXTSTEP, WebObjects architecture |
| Mobile | iOS/Android API (platform protocol) | Symbian, Blackberry architecture |
| Cloud | S3 / EC2 API (protocol) | Better servers from older vendors |
| Auth | OAuth (protocol) | Every clever per-app scheme |
| Crypto | Ethereum protocol | More elegant smart-contract VMs |

In each case, beautiful architectures lost to mediocre protocols that
everyone agreed on. The pattern: **architectures compete inside a protocol;
whoever sets the protocol decides what architectures are even possible.**

Agent infrastructure in mid-2026 is in the *pre-protocol* phase. Anthropic
donated MCP to the Linux Foundation in December 2025; the 2026-07 spec
candidate adds delegation chains but specifies neither identity nor revocation
semantics. The arXiv AIP draft introduces the idea of verifiable agent
delegation but leaves wire format and lifecycle open. No consensus exists on
trained-state portability between vendors, agent reversibility semantics, or
how a single human's "work-me" and "personal-me" agents should exchange
context without leaking.

I had spent six weeks on the local thing. The global thing was unattended.

So I pivoted.

---

## The six protocol drafts

I sat down to write small, opinionated drafts for the six protocols that
the next generation of agents needs and currently lacks. The constraints
were strict: each draft about 600-1500 words, with a small reference
implementation that any reader could run. Total reference implementation,
all six together: 1,304 lines of Python. Total spec text: roughly 5,800
words. All cryptography is real Ed25519 via the `cryptography` library;
verification is public-key only, with zero shared secrets on the wire.

### PROT-001 — Agent Identity

How does agent A prove to agent B that it represents human X?

OpenClaw identifies by Unix process. Hermes identifies by internal UUID.
Claude Agent SDK identifies by Anthropic-issued API key, which authenticates
to Anthropic, not to the other party. None of these compose across vendors.

PROT-001 specifies a chain-of-trust certificate: a human's master Ed25519
keypair signs delegation certs that bind agent pubkeys to scope strings and
expiries. Every agent-to-agent interaction presents the cert. Verification
needs only the principal's public key, exchanged once out-of-band. Master
keys stay offline; agent keys rotate frequently.

### PROT-002 — Capability Delegation

How does authority flow across agent-to-agent handoffs without amplifying?

OAuth scopes are flat strings; Macaroons attenuate well but mint awkwardly;
MCP's 2026-07 spec adds delegation but leaves attenuation semantics open.
PROT-002 specifies a provably-sound attenuation rule (child must be a
literal subset of parent's tool glob and arg matchers; TTL no longer than
parent remaining), cascading revocation, and embeds a PROT-001 cert in
every token. The Praxis v0.3 broker was the prototype; PROT-002 hardens the
wire format and removes secret-key tables.

### PROT-003 — Cross-Agent Audit

Can a third party reconstruct who did what under whose authority across
multiple cooperating agents?

Every system today has a per-agent log. None of them join. PROT-003
specifies a per-agent Ed25519-signed entry chain, a signed *envelope* that
can be shipped to auditors, and a cross-link field so a reconciling auditor
can stitch two chains at every cross-agent message. A truncation attack is
detectable via mandatory heartbeat entries. The whole thing is forty lines
of canonical-bytes-and-Ed25519.

### PROT-004 — Reversibility

If an action turns out wrong, can it be undone, and if not, did anyone
flag that beforehand?

PROT-004 specifies four reversibility classes:

- **R0** — trivial (agent reverts from own state)
- **R1** — mediated (target system supports undo within a deadline)
- **R2** — logged (irreversible at target, but enough info logged to
  reconstruct via auxiliary systems)
- **R3** — irreversible (cannot be undone by anyone we know)

Every action emitted to PROT-003 audit carries one. Workflow class is the
worst of constituents (one R3 step makes the whole workflow R3). Frameworks
that conform MUST surface R3 to a human before commission. This isn't a
technical novelty; it's a labelling protocol that lets the legal and
compliance layers reason about agent actions in a uniform way.

### PROT-005 — Trained State Portability

Can I take my agent's learned state with me when I switch vendors?

Today: no. Hermes Skills don't load into OpenClaw, OpenClaw bundles don't
load into Claude Skills, LoRA adapters from one vendor have no portable
manifest declaring their base model. PROT-005 specifies a signed JSON
envelope with six standard state types (LoRA adapter, skill library, RAG
index, preference set, softmax classifier, free form), an issuer
identity-cert chain, base-model declaration, and a payload SHA-256. It's
deliberately small. The signature scheme matches PROT-001 — meaning Bob can
verify Alice's trained-state export using only Alice's master public key.

This is the protocol I'd most like to see win, because it's the one with
the most immediate user pain: *I trained this agent for six months and now
my company switched LLM vendors and I have to start over*. PROT-005 says
the trained state belongs to the human, not the vendor.

### PROT-006 — Federated Coordination

How do my work-agent and my personal-agent talk without leaking context?

A single human has multiple personas. Today's tools either conflate them
(one Claude session, all roles visible) or fully separate them (multiple
accounts, no cross-talk). PROT-006 specifies persona agents as siblings
under one principal — same master key, distinct agent keys — exchanging
signed messages tagged with origin context. Recipients filter by tag using
pre-consent rules. Each cross-persona message creates an audit entry on
both sides, linked via PROT-003's cross-link field.

This is the most speculative of the six. But composed of PROT-001 +
PROT-002 + PROT-003, it's also the cheapest to demo: about 170 lines.

### Integration

All six run together in a single end-to-end demo. Alice's work persona
asks her personal persona for permission to share a trained-apprentice
envelope with Bob. The federated message is signed (PROT-006), accepted
based on a consent tag, triggers a capability derivation (PROT-002),
signed under Alice's identity (PROT-001), authorising an export (PROT-005)
which is flagged as R3-irreversible (PROT-004), with every step logged to
four independent chains that an auditor can later reconcile (PROT-003).

The whole demo runs in 80 milliseconds. Every signature is real Ed25519.
Every verification needs only Alice's master public key, fetched once
out-of-band.

---

## What's new in these vs. MCP, AIP, and friends

A fair question is: aren't all six of these in some standards-body roadmap
already? Mostly no, with one partial yes.

- **MCP 2026-07 RC** has delegation chains as a *roadmap item*; the spec
  language doesn't yet describe attenuation rules, revocation cascade, or
  embed the issuing identity's cert. PROT-002 fills those.
- **AIP arXiv draft** introduces verifiable delegation across MCP/A2A but
  leaves wire format and lifecycle to implementors. PROT-001 picks a
  concrete format and lifecycle.
- **Cross-agent audit** has no standards-body proposal at all that I can
  find. PROT-003 is, as far as I can tell, fresh.
- **Reversibility classes** are folklore in compliance circles. No spec
  formalises them for agent systems. PROT-004 is fresh.
- **Trained-state portability** is a recurring user complaint with no
  standards effort. PROT-005 is fresh.
- **Federated personas** is an obvious near-future need that nobody has
  drafted. PROT-006 is fresh.

So: five-and-a-bit out of six are not yet covered. That window will close
within twelve to eighteen months as Anthropic, Linux Foundation, and the
AIP authors fill the obvious gaps. Right now it's open.

---

## What I'm not pretending these drafts are

They are not standards. I have not submitted them anywhere. Standards
bodies are dominated by employed standards engineers at large companies,
recognised academic researchers, and long-time IETF/W3C contributors.
A first-time individual showing up with a 1,500-word draft gets, at best,
a polite *please contribute through working group X*.

I know this because I considered submitting them. The mathematics for
me are: *zero* chance any of these become standards via submission. The
chance via *artifact-driven adoption* (someone reads them, finds them
useful, builds on them, eventually the working group folds them in)
is non-zero but low.

These drafts are not products. They have no marketing budget. They are
not going on Hacker News next week. They are not the next OpenClaw.

What they are: a complete, self-consistent, six-piece thought about
what the next layer of agent infrastructure needs. Small enough to be
read in an afternoon. Implemented in working code. Verified against a
tamper test. Composing cleanly with PROT-001 + PROT-002 + PROT-003.

If you are hiring for an AI safety or alignment role and a candidate
sends you this — they have thought about agent systems at the right
altitude, at least once.

That is the only outcome I expect, and it is enough.

---

## What I'd tell someone building agents now

Three things, in decreasing order of confidence:

**One: don't build the twelfth framework.** OpenClaw and Hermes are not
going to be killed by a better single-process Python framework. They will
be subsumed by whatever protocols win. Build something that lets the
existing eleven interoperate, or audit, or be safer; do not build the
twelfth.

**Two: identify your protocol-shaped contribution before you commit
months.** A protocol-shaped contribution looks like: "here is the wire
format two of the existing systems should agree on for X." If you can't
phrase your project that way in a sentence, you're probably building a
framework. That's fine if you're learning. It's not fine if you're trying
to *matter* at scale.

**Three: the cheapest signal you can give a hiring manager that you can
think at the right altitude is to admit which of your code was wrong.**
A README that says "I spent N weeks on architecture; about half of it
turned out to be theater" is worth ten READMEs that pretend everything
shipped was load-bearing. Senior people in this field have all done the
same thing. They recognise the smell.

---

## Pointers

- [Repo](.) — twelve versions of Praxis, six protocol drafts, the reference
  implementations.
- [Specs](specs/) — the protocols, drafted as RFC-shaped markdown.
- [`praxis/protocols/demo_all.py`](praxis/protocols/demo_all.py) — 80 ms,
  all six protocols active, four chains verified.
- [`praxis-architecture.html`](praxis-architecture.html) — the twelve-version
  laboratory in which the six drafts crystallised.
- [`claude-shield/`](claude-shield/) — the 678-line piece that would
  survive a product cut.

If you're hiring for AI safety, agent infrastructure, or protocol-layer
work — I am looking. The artifacts above are how I think.

---

*This piece was written in one sitting after the cleanup pass that took
the reference implementations from HMAC stand-ins to real Ed25519. The
whole conversation that led here — including every place I was wrong and
every place someone pushed back — is in the commit history.*
