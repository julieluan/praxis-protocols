"""
PROT-002 Capability Delegation Protocol — reference implementation
(production crypto via cryptography lib).

Spec: specs/002-capability-delegation.md

Composes with PROT-001 identity: every capability embeds the issuer's PROT-001
cert. Signatures are real Ed25519, so the broker verifies tokens using only
the principal's public key — no secret-key lookup tables anywhere.
"""

import json
import time
import secrets
import fnmatch
from dataclasses import dataclass, field, asdict
from typing import Optional, Dict, List

from .identity import (
    Cert, Identity, sign_cert, verify_cert,
    sign, verify, pk_to_str, pk_from_str, _canonical,
    _scopes_subset, _scope_narrower_or_equal,
)


PROTOCOL_VERSION = 1


# ---- capability token -----------------------------------------------------
@dataclass
class Capability:
    v: int
    id: str
    tool: str
    arg_match: dict
    ttl: float
    issued_at: float
    agent: str                                  # holder's ed25519: pubkey string
    parent_id: Optional[str]
    issuer_cert: dict
    signature: str = ""
    revoked: bool = False                       # local state, not signed

    def to_dict(self) -> dict:
        return asdict(self)

    def unsigned(self) -> dict:
        d = self.to_dict()
        d.pop("signature", None)
        d.pop("revoked", None)
        return d

    def active(self, now: Optional[float] = None) -> bool:
        if self.revoked:
            return False
        if now is None:
            now = time.time()
        return self.issued_at - 60 <= now < self.issued_at + self.ttl + 60

    def authorizes(self, tool: str, args: dict, agent: str,
                    now: Optional[float] = None) -> bool:
        if not self.active(now):
            return False
        if agent != self.agent:
            return False
        if not fnmatch.fnmatch(tool, self.tool):
            return False
        for k, pat in self.arg_match.items():
            if not fnmatch.fnmatch(str(args.get(k, "")), pat):
                return False
        return True


@dataclass
class Decision:
    allowed: bool
    capability_id: Optional[str]
    reason: str


# ---- attenuation rule (spec § 4) ------------------------------------------
def narrower_or_equal(child_pat: str, parent_pat: str) -> bool:
    return _scope_narrower_or_equal(child_pat, parent_pat)


def _check_attenuation(parent: Capability, child_tool: str,
                        child_args: dict, child_ttl: float,
                        child_issued_at: float) -> Optional[str]:
    if not narrower_or_equal(child_tool, parent.tool):
        return (f"child tool '{child_tool}' is not a sound narrowing of parent "
                f"'{parent.tool}'")
    for k, parent_pat in parent.arg_match.items():
        if k not in child_args:
            return f"child must include parent's arg restriction '{k}'"
        if not narrower_or_equal(child_args[k], parent_pat):
            return (f"child arg '{k}'='{child_args[k]}' not within parent "
                    f"'{parent_pat}'")
    parent_remaining = (parent.issued_at + parent.ttl) - child_issued_at
    if child_ttl > parent_remaining + 1e-6:
        return (f"child ttl {child_ttl:.0f}s exceeds parent remaining "
                f"{parent_remaining:.0f}s")
    return None


# ---- spec § 5 -------------------------------------------------------------
def issue_root_capability(*, principal: Identity, holder_pubkey_str: str,
                           tool: str, arg_match: dict, ttl: float,
                           issuer_cert: Cert) -> Capability:
    """Spec § 5.1 — root issuance. The principal's master cert provides
    authority; the principal's agent key signs the token."""
    now = time.time()
    cap = Capability(
        v=PROTOCOL_VERSION,
        id="cap_" + secrets.token_hex(8),
        tool=tool, arg_match=dict(arg_match), ttl=ttl, issued_at=now,
        agent=holder_pubkey_str, parent_id=None,
        issuer_cert=issuer_cert.to_dict(),
        signature="",
    )
    cap.signature = sign(principal.agent_sk, _canonical(cap.unsigned()))
    return cap


def derive_capability(parent: Capability,
                       holder_identity: Identity,
                       child_tool: str,
                       child_arg_match: dict,
                       child_ttl: float,
                       child_agent_pubkey: str,
                       new_issuer_cert: Cert) -> Capability:
    """Spec § 5.2 — re-delegate. `holder_identity` is whoever currently holds
    the parent and is issuing the narrower child."""
    now = time.time()
    reason = _check_attenuation(parent, child_tool, child_arg_match,
                                  child_ttl, now)
    if reason is not None:
        raise ValueError(reason)
    child = Capability(
        v=PROTOCOL_VERSION,
        id="cap_" + secrets.token_hex(8),
        tool=child_tool, arg_match=dict(child_arg_match),
        ttl=child_ttl, issued_at=now,
        agent=child_agent_pubkey,
        parent_id=parent.id,
        issuer_cert=new_issuer_cert.to_dict(),
        signature="",
    )
    child.signature = sign(holder_identity.agent_sk,
                            _canonical(child.unsigned()))
    return child


# ---- broker (in-process; pubkey-only verification) ------------------------
class Broker:
    def __init__(self):
        self._caps: Dict[str, Capability] = {}
        self._children: Dict[str, List[str]] = {}
        self.audit_hook = None

    def install(self, cap: Capability,
                  trusted_principals: Optional[List["Ed25519PublicKey"]] = None):
        """Verify the token: signature + embedded cert chain. With Ed25519
        we need ZERO shared secrets — only the principal pubkey, which the
        caller pins from out-of-band knowledge."""
        cert = Cert.from_dict(cap.issuer_cert)
        # Pubkey-only verification of the cert against its declared principal.
        principal_pk = pk_from_str(cert.principal_pubkey)
        if trusted_principals is not None:
            principal_strs = {pk_to_str(p) for p in trusted_principals}
            if cert.principal_pubkey not in principal_strs:
                raise ValueError(f"cert principal {cert.principal_pubkey} "
                                  f"not in trusted_principals")
        if not verify_cert(cert, principal_pk):
            raise ValueError("issuer cert failed PROT-001 verification")

        # Cap signature is by whoever held the parent / acts as issuer = the
        # cert's agent pubkey.
        issuer_agent_pk = pk_from_str(cert.agent_pubkey)
        if not verify(issuer_agent_pk,
                       _canonical(cap.unsigned()), cap.signature):
            raise ValueError("capability signature invalid")

        self._caps[cap.id] = cap
        if cap.parent_id is not None:
            self._children.setdefault(cap.parent_id, []).append(cap.id)

    def check(self, tool: str, args: dict, agent: str) -> Decision:
        now = time.time()
        for cap in self._caps.values():
            if cap.authorizes(tool, args, agent, now):
                d = Decision(True, cap.id,
                              f"capability {cap.id} authorizes "
                              f"{tool}({args})")
                if self.audit_hook:
                    self.audit_hook("check", tool=tool, args=args,
                                     agent=agent, decision=d)
                return d
        d = Decision(False, None,
                      f"no active capability authorizes {tool}({args}) for "
                      f"agent={agent}")
        if self.audit_hook:
            self.audit_hook("check", tool=tool, args=args, agent=agent,
                             decision=d)
        return d

    def revoke(self, cap_id: str) -> int:
        if cap_id not in self._caps:
            return 0
        n = 0
        if not self._caps[cap_id].revoked:
            self._caps[cap_id].revoked = True
            n += 1
        for child_id in self._children.get(cap_id, []):
            n += self.revoke(child_id)
        if self.audit_hook:
            self.audit_hook("revoke", cap_id=cap_id, count=n)
        return n
