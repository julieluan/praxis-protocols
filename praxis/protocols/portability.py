"""
PROT-005 Trained State Portability — reference implementation
(production crypto via cryptography lib).

Spec: specs/005-trained-state-portability.md

Envelope is signed with the issuer's Ed25519 agent key; verification needs
only the principal pubkey + the embedded cert chain.
"""

import base64
import hashlib
import json
import time
from dataclasses import dataclass, asdict
from typing import Any, Optional

from .identity import (
    Identity, Cert, sign, verify, pk_to_str, pk_from_str,
    _canonical, verify_cert,
)


PROTOCOL_VERSION = 1
FORMAT_TAG = "praxis.trained_state.v1"


STATE_TYPES = {
    "lora_adapter",
    "skill_library",
    "rag_index",
    "preference_set",
    "softmax_classifier",
    "free_form",
}


@dataclass
class TrainedState:
    v: int
    format: str
    state_type: str
    base_model: dict
    modality: list
    metadata: dict
    payload_format: str
    payload_encoding: str
    payload: str
    payload_sha256: str
    issuer_cert: dict
    signature: str = ""

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "TrainedState":
        return cls(**d)

    def unsigned(self) -> dict:
        d = self.to_dict()
        d.pop("signature", None)
        return d


def _payload_bytes(obj: Any, payload_format: str) -> bytes:
    if payload_format == "json":
        return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()
    if payload_format in ("safetensors", "tar.gz"):
        if isinstance(obj, (bytes, bytearray)):
            return bytes(obj)
        raise ValueError(f"{payload_format} payload must already be bytes")
    raise ValueError(f"unknown payload_format: {payload_format}")


def _payload_decode(envelope: TrainedState) -> Any:
    if envelope.payload_encoding == "external_uri":
        raise NotImplementedError("external_uri payloads must be fetched out-of-band")
    raw = base64.b64decode(envelope.payload)
    if envelope.payload_format == "json":
        return json.loads(raw.decode())
    return raw


def save_state(state_obj: Any, *,
                identity: Identity,
                state_type: str,
                base_model: Optional[dict] = None,
                modality: Optional[list] = None,
                metadata: Optional[dict] = None,
                payload_format: str = "json",
                issuer_cert: Optional[Cert] = None) -> TrainedState:
    if state_type not in STATE_TYPES and ":" not in state_type:
        raise ValueError(f"unknown state_type '{state_type}' and not vendor-prefixed")
    raw = _payload_bytes(state_obj, payload_format)
    digest = hashlib.sha256(raw).hexdigest()
    cert = issuer_cert or identity.issue_self_cert(scopes=["state.export.*"])
    env = TrainedState(
        v=PROTOCOL_VERSION,
        format=FORMAT_TAG,
        state_type=state_type,
        base_model=base_model or {},
        modality=modality or ["text"],
        metadata={
            **(metadata or {}),
            "created_at": (metadata or {}).get("created_at", time.time()),
        },
        payload_format=payload_format,
        payload_encoding="inline_base64",
        payload=base64.b64encode(raw).decode(),
        payload_sha256=digest,
        issuer_cert=cert.to_dict(),
        signature="",
    )
    env.signature = sign(identity.agent_sk, _canonical(env.unsigned()))
    return env


def load_state(envelope: TrainedState,
                *, trusted_principal_pubkey,
                _lookup=None) -> Any:                       # _lookup unused
    """Verifies signature + cert chain + hash. Pubkey-only."""
    if envelope.v != PROTOCOL_VERSION:
        raise ValueError(f"unsupported envelope version {envelope.v}")
    if envelope.format != FORMAT_TAG:
        raise ValueError(f"unknown format tag '{envelope.format}'")

    cert = Cert.from_dict(envelope.issuer_cert)
    if cert.principal_pubkey != pk_to_str(trusted_principal_pubkey):
        raise ValueError("envelope signed by an untrusted principal")
    if not verify_cert(cert, trusted_principal_pubkey):
        raise ValueError("PROT-001 cert verification failed")

    agent_pk = pk_from_str(cert.agent_pubkey)
    if not verify(agent_pk, _canonical(envelope.unsigned()), envelope.signature):
        raise ValueError("envelope signature mismatch — tampered")

    raw = base64.b64decode(envelope.payload)
    if hashlib.sha256(raw).hexdigest() != envelope.payload_sha256:
        raise ValueError("payload hash mismatch — bytes were modified")

    return _payload_decode(envelope)


def inspect(envelope: TrainedState) -> dict:
    return {
        "state_type":     envelope.state_type,
        "base_model":     envelope.base_model,
        "modality":       envelope.modality,
        "metadata":       envelope.metadata,
        "payload_sha256": envelope.payload_sha256,
        "issuer_principal_pubkey": envelope.issuer_cert.get("principal_pubkey"),
    }
