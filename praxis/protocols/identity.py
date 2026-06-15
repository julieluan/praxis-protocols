"""
PROT-001 Agent Identity Protocol — reference implementation (production crypto).

Spec: specs/001-agent-identity.md

Uses real Ed25519 via the `cryptography` library (cryptography>=42).
Pubkey-only verification means there is NO secret-key lookup table anywhere
in this codebase; verifiers only need the principal's public key, exactly as
the spec requires.

Wire format: pubkeys and signatures are encoded as "ed25519:<hex>" strings
for JSON friendliness. The raw bytes underneath are the standard Ed25519
32-byte pubkey / 64-byte signature.
"""

import json
import time
from dataclasses import dataclass, asdict, field
from typing import Optional, List

from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey, Ed25519PublicKey,
)
from cryptography.hazmat.primitives.serialization import (
    Encoding, PublicFormat, PrivateFormat, NoEncryption,
)
from cryptography.exceptions import InvalidSignature


PROTOCOL_VERSION = 1
DEFAULT_TTL_SECONDS = 3600
CLOCK_SKEW_SECONDS = 60


# ---- key encoding ---------------------------------------------------------
def pk_to_str(pk: Ed25519PublicKey) -> str:
    raw = pk.public_bytes(Encoding.Raw, PublicFormat.Raw)
    return "ed25519:" + raw.hex()


def pk_from_str(s: str) -> Ed25519PublicKey:
    if not s.startswith("ed25519:"):
        raise ValueError(f"not an ed25519 pubkey string: {s[:20]}")
    raw = bytes.fromhex(s.split(":", 1)[1])
    return Ed25519PublicKey.from_public_bytes(raw)


def sk_to_bytes(sk: Ed25519PrivateKey) -> bytes:
    return sk.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption())


def sk_from_bytes(raw: bytes) -> Ed25519PrivateKey:
    return Ed25519PrivateKey.from_private_bytes(raw)


# ---- sign / verify (the production primitives the spec normatively requires)
def sign(sk: Ed25519PrivateKey, message: bytes) -> str:
    """Spec § 8 — Ed25519 sign over canonical bytes."""
    return "ed25519:" + sk.sign(message).hex()


def verify(pk: Ed25519PublicKey, message: bytes, signature: str) -> bool:
    """Spec § 8 — pubkey-only verify. No secret lookup."""
    if not signature.startswith("ed25519:"):
        return False
    try:
        sig_bytes = bytes.fromhex(signature.split(":", 1)[1])
    except ValueError:
        return False
    try:
        pk.verify(sig_bytes, message)
        return True
    except InvalidSignature:
        return False


# ---- canonical serialization ----------------------------------------------
def _canonical(d: dict) -> bytes:
    return json.dumps(d, sort_keys=True, separators=(",", ":")).encode("utf-8")


# ---- backwards-compat shims (other protocol modules call these) ----------
def _sign(secret_key: Ed25519PrivateKey, message: bytes) -> str:
    return sign(secret_key, message)


def _verify(public_key: Ed25519PublicKey, message: bytes,
            signature: str, _secret_lookup=None) -> bool:
    """Compatibility wrapper kept while other modules migrate. The
    `_secret_lookup` argument is now unused — pubkey is sufficient."""
    return verify(public_key, message, signature)


# ---- cert (spec § 4) -----------------------------------------------------
@dataclass
class Cert:
    v: int
    principal_pubkey: str           # "ed25519:..."
    agent_pubkey: str               # "ed25519:..."
    issued_at: float
    valid_until: float
    scopes: List[str] = field(default_factory=list)
    parent_cert: Optional[dict] = None
    signature: str = ""

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Cert":
        return cls(**d)

    def unsigned(self) -> dict:
        d = self.to_dict()
        d.pop("signature", None)
        return d


# ---- identity bundle ------------------------------------------------------
class Identity:
    """A principal with offline master keypair and an online agent keypair.

    The master key is kept in memory here for demo simplicity; production
    deployments should keep it in a hardware token / passphrase-encrypted
    file and only unlock it for the brief moment of cert issuance.
    """

    def __init__(self, name: str = ""):
        self.name = name
        self.master_sk = Ed25519PrivateKey.generate()
        self.agent_sk = Ed25519PrivateKey.generate()
        self.master_pk = self.master_sk.public_key()
        self.agent_pk = self.agent_sk.public_key()

    # str aliases for use as dict keys / JSON values
    @property
    def master_pubkey(self) -> str:
        return pk_to_str(self.master_pk)

    @property
    def agent_pubkey(self) -> str:
        return pk_to_str(self.agent_pk)

    def issue_self_cert(self, scopes: List[str],
                         ttl_seconds: int = DEFAULT_TTL_SECONDS) -> Cert:
        return sign_cert(
            principal_sk=self.master_sk,
            principal_pk=self.master_pk,
            agent_pk=self.agent_pk,
            scopes=scopes, ttl_seconds=ttl_seconds,
        )

    def derive_subagent_cert(self, parent_cert: Cert,
                              subagent_pk: Ed25519PublicKey,
                              scopes: List[str],
                              ttl_seconds: int = DEFAULT_TTL_SECONDS) -> Cert:
        if not _scopes_subset(scopes, parent_cert.scopes):
            raise ValueError("subagent scopes are not a subset of parent")
        now = time.time()
        child = Cert(
            v=PROTOCOL_VERSION,
            principal_pubkey=parent_cert.principal_pubkey,
            agent_pubkey=pk_to_str(subagent_pk),
            issued_at=now,
            valid_until=min(parent_cert.valid_until, now + ttl_seconds),
            scopes=list(scopes),
            parent_cert=parent_cert.to_dict(),
            signature="",
        )
        # Signed by the parent's holder (the caller, presumably an Identity
        # whose agent_pk == parent_cert.agent_pubkey).
        child.signature = sign(self.agent_sk, _canonical(child.unsigned()))
        return child


# ---- spec § 5 — protocol functions ---------------------------------------
def sign_cert(*, principal_sk: Ed25519PrivateKey,
              principal_pk: Ed25519PublicKey,
              agent_pk: Ed25519PublicKey,
              scopes: List[str],
              ttl_seconds: int = DEFAULT_TTL_SECONDS) -> Cert:
    """Spec § 5.1 — principal signs a self-issued agent cert."""
    now = time.time()
    cert = Cert(
        v=PROTOCOL_VERSION,
        principal_pubkey=pk_to_str(principal_pk),
        agent_pubkey=pk_to_str(agent_pk),
        issued_at=now,
        valid_until=now + ttl_seconds,
        scopes=list(scopes),
        parent_cert=None,
        signature="",
    )
    cert.signature = sign(principal_sk, _canonical(cert.unsigned()))
    return cert


def verify_cert(cert: Cert, trusted_principal_pk: Ed25519PublicKey,
                now: Optional[float] = None,
                _lookup=None) -> bool:                  # _lookup unused now
    """Spec § 5.2 — verify a cert (chained or root) against a trusted principal.
    Pubkey-only — no secret key required."""
    if cert.v != PROTOCOL_VERSION:
        return False
    if now is None:
        now = time.time()
    if not (cert.issued_at - CLOCK_SKEW_SECONDS <= now
            < cert.valid_until + CLOCK_SKEW_SECONDS):
        return False
    if cert.principal_pubkey != pk_to_str(trusted_principal_pk):
        return False

    if cert.parent_cert is None:
        return verify(trusted_principal_pk,
                       _canonical(cert.unsigned()), cert.signature)

    parent = Cert.from_dict(cert.parent_cert)
    if not verify_cert(parent, trusted_principal_pk, now):
        return False
    if not _scopes_subset(cert.scopes, parent.scopes):
        return False
    parent_agent_pk = pk_from_str(parent.agent_pubkey)
    return verify(parent_agent_pk, _canonical(cert.unsigned()), cert.signature)


# ---- scope subset checks --------------------------------------------------
def _scope_narrower_or_equal(child: str, parent: str) -> bool:
    if child == parent:
        return True
    if any(ch in child for ch in "*?["):
        return False
    import fnmatch
    return fnmatch.fnmatch(child, parent)


def _scopes_subset(child_scopes: List[str], parent_scopes: List[str]) -> bool:
    return all(
        any(_scope_narrower_or_equal(c, p) for p in parent_scopes)
        for c in child_scopes
    )
