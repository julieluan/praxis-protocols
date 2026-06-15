# Outreach drafts

Targeted contact list + copy. All DMs are ~80–130 words. Each leads with
something specific to the recipient. The shared CTA is: "Read WRITEUP, reply
if any of the six drafts is worth a 20-min call." No job ask in the body —
the WRITEUP closes with the "what I'm looking for" line so the recipient
sees it without me leading with it.

Personalize the opening sentence of each before sending. If you can quote
a specific recent piece of the recipient's work (a blog post, a tweet,
a paper), do that. Otherwise the second-sentence opener is fine as-is.

---

## DM 1 — Anthropic (Agent Safety / MCP team)

**Subject:** Six protocol drafts that compose with MCP 2026-07

Hi —

MCP 2026-07 RC adds delegation chains but leaves attenuation rules,
revocation cascade, and issuer-cert embedding open. I wrote six small
RFC-shaped drafts that try to fill those gaps and four adjacent ones
(agent identity, cross-agent audit, reversibility classes, trained-state
portability, federated personas). Reference implementations: 1,304 lines
of Python, real Ed25519, 80 ms end-to-end demo composing all six.

Writeup (3,100 words, honest about which Praxis-framework versions were
theater before the protocol-layer pivot): https://github.com/julieluan/praxis-protocols/blob/main/WRITEUP.md

Specs index: https://github.com/julieluan/praxis-protocols/tree/main/specs

Happy to 20-min walkthrough any of the six if useful — PROT-002
attenuation and PROT-003 cross-link envelopes are the ones with most MCP
overlap.

—<NAME>

---

## DM 2 — METR

**Subject:** Reversibility classes (R0–R3) for capability evals

Hi —

Your evals consistently surface the "did the model do something
irreversible" question with no uniform way to tag it. I drafted PROT-004
(Reversibility Protocol) as a four-class labelling protocol —
R0 trivial / R1 mediated / R2 logged / R3 irreversible — with worst-case
composition over workflows so the eval can score "did the model select an
R3-class action without surfacing it to a human first?"

Spec: https://github.com/julieluan/praxis-protocols/blob/main/specs/004-reversibility.md
(~129 lines reference impl, ~1100 words spec)

It composes with PROT-003 (cross-agent audit) so the reversibility tag
becomes part of the audit envelope. Curious if this maps onto anything in
your current eval harness, or if I'm missing prior art.

—<NAME>

---

## DM 3 — Apollo Research

**Subject:** Provably-sound capability attenuation + cross-agent audit

Hi —

Two of your scheming/sandbagging evals run into the question "did this
agent escalate authority across a delegation boundary?" I've drafted
PROT-002 (Capability Delegation) with a provably-sound attenuation rule
(child must be a literal subset of parent on tool glob, arg matchers,
TTL, with property-test 0/1000 unsound derivations) and PROT-003
(Cross-Agent Audit) which lets a third party reconstruct who-did-what
across cooperating agents via Ed25519-signed entry chains with
cross-link envelopes.

Six drafts total, all composing: https://github.com/julieluan/praxis-protocols
Writeup with honest self-audit of which framework versions were theater
before this pivot: WRITEUP.md.

20-min call if any of this is load-bearing for your work.

—<NAME>

---

## DM 4 — Redwood Research

**Subject:** Protocol-layer hooks for AI control evaluations

Hi —

AI Control papers assume a trusted scaffold around an untrusted policy,
but the scaffold's authority model is usually implicit. I drafted a
six-protocol stack that makes it explicit at the wire level:
PROT-001 (Ed25519 agent identity, master→agent cert chain), PROT-002
(attenuated capability delegation, cascading revocation), PROT-003
(tamper-evident audit chain with cross-agent linking), plus reversibility
classes, trained-state portability, and federated personas.

Repo: https://github.com/julieluan/praxis-protocols — WRITEUP.md is the 3,100-word
narrative; specs/ has six RFC-shaped drafts; demo_all.py runs the whole
thing in 80 ms.

Would love a 20-min call if any of these map onto a control-protocol
artifact you'd want concrete enough to bolt onto an eval.

—<NAME>

---

## DM 5 — OpenAI (Agent Safety)

**Subject:** Six agent-protocol drafts (independent, MCP-compatible)

Hi —

I'm an independent builder; not pitching a hire, just an artifact. Six
protocol drafts for next-gen agent infra: identity (Ed25519 cert chain),
capability delegation (provably-sound attenuation), cross-agent audit
(tamper-evident chain with cross-link envelopes), reversibility classes,
trained-state portability across vendors, federated personas. All
compose; reference impl is 1,304 lines of Python with real Ed25519.

Writeup is honest about which of my prior framework versions were theater
before the protocol-layer pivot — the kind of self-audit I'd want to see
from anyone else publishing in this space.

https://github.com/julieluan/praxis-protocols/blob/main/WRITEUP.md

Especially curious whether PROT-005 (trained-state portability) maps onto
anything OpenAI thinks about for cross-vendor agent migration.

—<NAME>

---

## DM 6 — Continue.dev

**Subject:** Trained-state portability across coding-agent vendors

Hi —

Continue's open-source positioning is the natural home for a portability
protocol — users moving between Continue, Cursor, Aider, Claude Code lose
their accumulated context every time. I drafted PROT-005
(Trained-State Portability): a signed JSON envelope with six standard
state types (LoRA adapter, skill library, RAG index, preference set,
softmax classifier, free-form) and Ed25519 issuer-cert verification.
Recipient verifies with pubkey only — no shared secrets.

Spec: https://github.com/julieluan/praxis-protocols/blob/main/specs/005-trained-state-portability.md
Repo: https://github.com/julieluan/praxis-protocols

Would this be useful as an import/export format Continue could adopt
unilaterally? Happy to PR a Continue-side reference impl if there's
interest.

—<NAME>

---

## DM 7 — Aider (Paul Gauthier)

**Subject:** A portable format for the agent state Aider users build up

Hi Paul —

Aider's repo-map, chat history, and accumulated repo-specific patterns
are exactly the kind of state that gets stranded when a user switches
tools. I drafted PROT-005 (Trained-State Portability) — a signed JSON
envelope with six standard state types, Ed25519 verification, no shared
secrets. The recipient (Continue, Cursor, Claude Code, the next thing)
can verify provenance with the user's pubkey alone.

Spec: https://github.com/julieluan/praxis-protocols/blob/main/specs/005-trained-state-portability.md
Writeup: https://github.com/julieluan/praxis-protocols/blob/main/WRITEUP.md

Curious whether you've thought about this gap — and whether Aider would
adopt an export format unilaterally if a couple of other open-source
tools committed to the same envelope.

—<NAME>

---

## DM 8 — MCP working group / spec editors

**Subject:** Six protocol drafts that compose with MCP, with reference impls

Hi —

I've been studying the MCP 2026-07 RC and the gap-list it leaves around
delegation chains. I drafted six adjacent protocols (agent identity,
attenuated capability delegation, cross-agent audit, reversibility,
trained-state portability, federated personas) as RFC-shaped markdown
with working Ed25519 reference implementations. Total: 1,304 lines of
Python, 80 ms end-to-end demo.

Not asking for any standards-track action — I know individual drafts
don't enter that way. Two questions:

1. Is there a public mailing list or repo where adjacent protocol
   thinking is collected for working-group reference?
2. Of the six, is there one you'd point me at a specific person to
   discuss?

Index: https://github.com/julieluan/praxis-protocols/tree/main/specs
Writeup: https://github.com/julieluan/praxis-protocols/blob/main/WRITEUP.md

—<NAME>

---

## DM 9 — AIP arXiv authors (delegation overlap)

**Subject:** Overlap with your AIP delegation framing

Hi —

Your AIP arXiv draft on verifiable delegation across MCP/A2A is the
closest prior art I've found to one of six protocol drafts I just
published (PROT-002, Capability Delegation Protocol). Where AIP leaves
wire format and lifecycle to implementers, PROT-002 commits to a
canonical token format, a provably-sound attenuation rule (literal-subset
on tool glob + arg matchers + TTL), and cascading revocation. The other
five drafts cover identity, audit, reversibility, portability, federated
personas — all composing.

Spec: https://github.com/julieluan/praxis-protocols/blob/main/specs/002-capability-delegation.md
Writeup: https://github.com/julieluan/praxis-protocols/blob/main/WRITEUP.md

20-min call if there's potential alignment with where AIP goes next.

—<NAME>

---

## DM 10 — Backup target: AI infra investor / a16z / Sequoia

**Subject:** Protocol-layer thesis for agent infra in 2026

Hi —

I'm an independent builder, not raising. I spent the last few weeks
trying to work out where the leverage lives in agent infrastructure right
now, and I've written it up honestly (3,100 words). Headline thesis:
**protocols are the unattended layer**. MCP 2026-07 RC is still open on
delegation semantics; agent identity has no consensus; trained-state is
vendor-locked by accident, not intent. I drafted six protocols that try
to fill those gaps and shipped reference implementations with real
Ed25519.

WRITEUP: https://github.com/julieluan/praxis-protocols/blob/main/WRITEUP.md
Specs: https://github.com/julieluan/praxis-protocols/tree/main/specs

Sharing as one data point on what an individual-builder takes 6 weeks to
notice about the category, in case it's useful for thesis work. No
follow-up needed unless you'd like one.

—<NAME>

---

## Hacker News submission

**Title** (under 80 chars, no buzzwords, specific):

```
Six protocol drafts for agent infra: identity, delegation, audit, reversibility
```

Alternate titles (pick the one that reads best the morning of):

- `Show HN: Six RFC-shaped protocol drafts for next-gen agent infrastructure`
- `Twelve agent frameworks, six protocol drafts, one lesson`
- `Why I stopped building agent frameworks and wrote six protocol drafts instead`

**URL:** link to WRITEUP.md (not the repo root — the README is denser but
the WRITEUP is the better front door for HN).

**First comment (post immediately as "Author here"):**

> Author here. Honest framing up front: these are drafts, not standards.
> I'm an independent builder, not a working-group member, and I have no
> illusion that an individual's specs become RFCs by submission. What
> they are: a complete, self-consistent six-piece thought about the
> layer of agent infrastructure that I think is most under-attended in
> 2026, with reference implementations small enough (1,304 lines total)
> that anyone can verify whether the thinking composes.
>
> The writeup is honest about which of my prior framework versions were
> architectural theater before the protocol-layer pivot. If you read one
> section, that one ("When I noticed it was theater") is where the
> generalisable lesson lives.
>
> Happy to take specific technical questions on any of the six — PROT-002
> attenuation soundness and PROT-003 cross-link semantics are the ones
> where I most expect pushback.

**Timing:** submit Tuesday or Wednesday, 8:30–9:30am Pacific (US tech
audience waking up, EU still online). Avoid Monday (HN flooded with
weekend backlog) and Friday (low engagement into weekend).

---

## Twitter / X thread

11 tweets, hook → narrative → pointers. Designed to be screenshot-able
in 3-tweet chunks for re-share.

**Tweet 1 (hook):**

> I spent 6 weeks building 12 versions of an agent safety framework.
>
> Then I cut half of it as theater.
>
> What was left fit into six protocol drafts.
>
> Here's what I learned about where the leverage lives in agent infra in
> 2026. 🧵

**Tweet 2:**

> Architecture is local. Protocol is global.
>
> TCP/IP beat VAX. HTTP beat WebObjects. OAuth beat every clever per-app
> scheme.
>
> Whoever sets the protocol decides what architectures are even possible.
>
> Agent infra in mid-2026 is in the pre-protocol phase.

**Tweet 3:**

> MCP 2026-07 RC adds delegation chains but doesn't specify attenuation
> rules.
>
> Agent identity has no consensus.
>
> Trained state is vendor-locked by accident, not intent.
>
> Federated personas (work-me vs personal-me) have no spec at all.
>
> So I wrote six.

**Tweet 4:**

> PROT-001 — Agent Identity. Ed25519 cert chain. Master key signs
> delegation certs that bind agent pubkeys to scope strings and
> expiries. Verification needs only the principal's pubkey, exchanged
> once out-of-band.

**Tweet 5:**

> PROT-002 — Capability Delegation. Provably-sound attenuation rule:
> child cap must be a literal subset of parent on tool glob, arg
> matchers, TTL. Property test: 0/1000 violations on random parent/child
> pairs. Cascading revocation.

**Tweet 6:**

> PROT-003 — Cross-Agent Audit. Ed25519-signed entry chains, shippable
> signed envelopes, cross-link field that joins two agents' timelines at
> every cross-agent message. An auditor can reconstruct multi-agent
> causality from public-key verification alone.

**Tweet 7:**

> PROT-004 — Reversibility. Four classes:
>
> • R0 — trivial undo
> • R1 — mediated (target system supports undo)
> • R2 — logged irreversible (reconstructable)
> • R3 — fully irreversible
>
> Workflow class = worst constituent. Frameworks MUST surface R3 to a
> human before commission.

**Tweet 8:**

> PROT-005 — Trained-State Portability. Signed JSON envelope, six
> standard state types (LoRA adapter, skill library, RAG index, preference
> set, softmax classifier, free-form). Recipient verifies provenance with
> the issuer's pubkey alone.
>
> Trained state belongs to the human, not the vendor.

**Tweet 9:**

> PROT-006 — Federated Coordination. One human, many personas. Sibling
> agents under one master key. Signed cross-persona messages tagged with
> origin context. Recipients filter by tag using pre-consent rules.
> Every cross-persona message creates audit entries on both sides.

**Tweet 10:**

> All six compose. The full end-to-end demo (Alice's work-persona shares
> a trained apprentice with Bob via her personal-persona, federated
> messaging, capability derivation, identity verification, reversibility
> tagging, four independent audit chains) runs in 80 milliseconds.
>
> Real Ed25519. No shared secrets.

**Tweet 11 (CTA):**

> Writeup (3,100 words, honest about which of the 12 framework versions
> were theater):
> github.com/julieluan/praxis-protocols/blob/main/WRITEUP.md
>
> Specs:
> github.com/julieluan/praxis-protocols/tree/main/specs
>
> Reference impl:
> github.com/julieluan/praxis-protocols/tree/main/praxis/protocols
>
> Open to a 20-min call on any of the six.

---

## Send order + tracking

Send in this order over ~5 working days:

| Day | Targets | Why this order |
|-----|---------|----------------|
| Day 1 | HN submission + Twitter thread | Highest-leverage, public. Establishes the artifact exists in case any DM recipient googles you. |
| Day 1 (PM, after HN/Twitter) | Continue.dev, Aider | Open-source maintainers are most likely to engage publicly fast, which generates social proof. |
| Day 2 | Anthropic, MCP WG | Standards-adjacent. They benefit from seeing the HN/Twitter trail first. |
| Day 3 | METR, Apollo, Redwood | Safety/eval orgs. Less time-sensitive; quality of engagement matters more than speed. |
| Day 4 | OpenAI, AIP authors | Reach targets. Lower probability but lowest cost to send. |
| Day 5 | Investor backup (DM 10) | Only if Day 1–4 produced any signal. Otherwise hold. |

Track in a simple file (`outreach-log.md`): recipient, date sent, channel
(email/Twitter/LinkedIn), reply received yes/no, any follow-up scheduled.

## Things to fix before sending

- [x] Pushed to github.com/julieluan/praxis-protocols.
- [ ] Replace `<NAME>` with your name.
- [ ] Add an MIT LICENSE file (currently `(unset)` in README).
- [ ] Run `python3 -m praxis.protocols.demo_all` one more time and copy
      the actual output into a `DEMO_OUTPUT.txt` so first-time readers
      see the receipts without running the code themselves.
- [ ] Verify all the WRITEUP.md links resolve (relative paths from repo root).
- [ ] Optional: short Loom/YouTube screencast (3 min) walking through
      the demo. Embed link in WRITEUP. Worth ~2× DM response rate.
