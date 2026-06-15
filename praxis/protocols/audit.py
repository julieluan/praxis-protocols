"""
PROT-003 Cross-Agent Audit Protocol — reference implementation
(production crypto via cryptography lib).

Spec: specs/003-cross-agent-audit.md

Each chain entry is signed with the agent's Ed25519 secret key over
`prev_sig || canonical(entry without sig)`. Any third party with the agent's
pubkey can walk the chain and verify each step — no shared secret needed.
"""

import json
import time
import hashlib
from dataclasses import dataclass, field, asdict
from typing import Optional, List

from .identity import Identity, Cert, sign, verify, pk_from_str, _canonical


PROTOCOL_VERSION = 1
GENESIS_SIG = "ed25519:" + "0" * 128         # 64-byte sig in hex, all zeros


@dataclass
class AuditEntry:
    v: int
    seq: int
    ts: float
    agent: str
    principal: str
    action: str
    details: dict
    decision: str
    capability: Optional[str]
    reason: str
    links: List[dict] = field(default_factory=list)
    prev_sig: str = GENESIS_SIG
    sig: str = ""

    def unsigned(self) -> dict:
        d = asdict(self)
        d.pop("sig", None)
        return d


@dataclass
class AuditEnvelope:
    v: int
    agent: str
    head_ts: float
    first_seq: int
    last_seq: int
    first_sig: str
    last_sig: str
    merkle_root: str
    issuer_cert: dict
    envelope_sig: str = ""

    def unsigned(self) -> dict:
        d = asdict(self)
        d.pop("envelope_sig", None)
        return d


class AuditChain:
    """One agent's audit chain. Real Ed25519 signing; pubkey-only verification."""

    def __init__(self, identity: Identity, cert: Cert):
        self.identity = identity
        self.cert = cert
        self.entries: List[AuditEntry] = []

    # ---- write -----------------------------------------------------------
    def append(self, *, action: str, decision: str = "allow",
                details: Optional[dict] = None,
                capability: Optional[str] = None,
                reason: str = "",
                links: Optional[List[dict]] = None) -> AuditEntry:
        prev = self.entries[-1].sig if self.entries else GENESIS_SIG
        entry = AuditEntry(
            v=PROTOCOL_VERSION,
            seq=len(self.entries),
            ts=time.time(),
            agent=self.cert.agent_pubkey,
            principal=self.cert.principal_pubkey,
            action=action,
            details=dict(details or {}),
            decision=decision,
            capability=capability,
            reason=reason,
            links=list(links or []),
            prev_sig=prev,
            sig="",
        )
        blob = (prev + json.dumps(entry.unsigned(), sort_keys=True,
                                   separators=(",", ":"))).encode()
        entry.sig = sign(self.identity.agent_sk, blob)
        self.entries.append(entry)
        return entry

    # ---- read / verify ---------------------------------------------------
    def verify(self) -> tuple[bool, Optional[int], str]:
        """Pubkey-only verification. Anyone with the agent's pubkey can do this."""
        agent_pk = pk_from_str(self.cert.agent_pubkey)
        prev = GENESIS_SIG
        for i, e in enumerate(self.entries):
            if e.prev_sig != prev:
                return False, i, "prev_sig mismatch"
            blob = (prev + json.dumps(e.unsigned(), sort_keys=True,
                                       separators=(",", ":"))).encode()
            if not verify(agent_pk, blob, e.sig):
                return False, i, "Ed25519 signature failed"
            prev = e.sig
        return True, None, "ok"

    # ---- envelope (spec § 6) ---------------------------------------------
    def envelope(self, first_seq: Optional[int] = None,
                  last_seq: Optional[int] = None) -> AuditEnvelope:
        if first_seq is None:
            first_seq = 0
        if last_seq is None:
            last_seq = len(self.entries) - 1
        if not self.entries:
            raise ValueError("empty chain")
        first = self.entries[first_seq]
        last = self.entries[last_seq]
        h = hashlib.sha256()
        for e in self.entries[first_seq:last_seq + 1]:
            h.update(e.sig.encode())
        merkle_root = h.hexdigest()
        env = AuditEnvelope(
            v=PROTOCOL_VERSION,
            agent=self.cert.agent_pubkey,
            head_ts=last.ts,
            first_seq=first_seq, last_seq=last_seq,
            first_sig=first.sig, last_sig=last.sig,
            merkle_root=merkle_root,
            issuer_cert=self.cert.to_dict(),
        )
        blob = json.dumps(env.unsigned(), sort_keys=True,
                          separators=(",", ":")).encode()
        env.envelope_sig = sign(self.identity.agent_sk, blob)
        return env

    def link_to(self, other_envelope: AuditEnvelope) -> dict:
        return {
            "agent": other_envelope.agent,
            "envelope_head_sig": other_envelope.last_sig,
            "envelope_first_seq": other_envelope.first_seq,
            "envelope_last_seq":  other_envelope.last_seq,
        }


def verify_envelope(env: AuditEnvelope,
                     lookup=None) -> bool:                  # lookup unused
    """Third-party verification. Pubkey-only — `lookup` argument retained for
    backward compatibility with earlier (HMAC stand-in) code paths."""
    cert = Cert.from_dict(env.issuer_cert)
    agent_pk = pk_from_str(cert.agent_pubkey)
    blob = json.dumps(env.unsigned(), sort_keys=True,
                       separators=(",", ":")).encode()
    return verify(agent_pk, blob, env.envelope_sig)
