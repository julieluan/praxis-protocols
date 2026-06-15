"""
PROT-006 Federated Coordination Protocol — reference implementation
(production crypto via cryptography lib).

Spec: specs/006-federated-coordination.md

Composes PROT-001 (identity), PROT-002 (capability), PROT-003 (audit). All
signatures are Ed25519; receivers verify with pubkey alone.
"""

import json
import time
import secrets
import fnmatch
from dataclasses import dataclass, asdict, field
from typing import Optional, List

from .identity   import Identity, Cert, sign, verify, pk_from_str, _canonical
from .delegation import Capability
from .audit      import AuditChain


PROTOCOL_VERSION = 1


@dataclass
class Message:
    v: int
    msg_id: str
    from_agent: str
    to_agent: str
    in_reply_to: Optional[str]
    kind: str
    body: dict
    context_tags: List[str]
    capability: Optional[dict]
    audit_link: dict
    sender_cert: dict
    signature: str = ""

    def unsigned(self) -> dict:
        d = asdict(self)
        d.pop("signature", None)
        return d


class Persona:
    """An agent representing the human in one specific context."""

    def __init__(self, name: str, identity: Identity, default_scopes: List[str]):
        self.name = name
        self.identity = identity
        self.cert = identity.issue_self_cert(scopes=default_scopes)
        self.audit = AuditChain(identity, self.cert)
        self.consent_rules: List[tuple] = []

    def add_consent(self, tag_pattern: str, allow: bool):
        self.consent_rules.append((tag_pattern, allow))

    def consents(self, tags: List[str]) -> tuple[bool, str]:
        for tag in tags:
            for pat, allow in self.consent_rules:
                if fnmatch.fnmatch(tag, pat):
                    return allow, f"tag '{tag}' matched rule '{pat}' → {'allow' if allow else 'deny'}"
        return False, "no consent rule matched (default deny)"


class Federation:
    def __init__(self):
        self.personas: dict[str, Persona] = {}

    def join(self, persona: Persona):
        self.personas[persona.cert.agent_pubkey] = persona

    # ---- sign + verify a Message ----------------------------------------
    def _sign_message(self, persona: Persona, msg: Message) -> Message:
        msg.signature = sign(persona.identity.agent_sk, _canonical(msg.unsigned()))
        return msg

    def _verify_message(self, msg: Message) -> bool:
        """Pubkey-only verification."""
        try:
            sender_pk = pk_from_str(msg.from_agent)
        except ValueError:
            return False
        return verify(sender_pk, _canonical(msg.unsigned()), msg.signature)

    # ---- spec § 6.1 ------------------------------------------------------
    def send(self, *, sender: Persona, recipient: Persona,
              kind: str, body: dict,
              context_tags: List[str],
              capability: Optional[Capability] = None,
              in_reply_to: Optional[str] = None) -> Message:
        sender_envelope = sender.audit.envelope() if sender.audit.entries else None
        link = {"envelope_head_sig": sender_envelope.last_sig
                if sender_envelope else "ed25519:" + "0" * 128}

        msg = Message(
            v=PROTOCOL_VERSION,
            msg_id="msg_" + secrets.token_hex(8),
            from_agent=sender.cert.agent_pubkey,
            to_agent=recipient.cert.agent_pubkey,
            in_reply_to=in_reply_to,
            kind=kind,
            body=dict(body),
            context_tags=list(context_tags),
            capability=capability.to_dict() if capability else None,
            audit_link=link,
            sender_cert=sender.cert.to_dict(),
            signature="",
        )
        self._sign_message(sender, msg)

        sender.audit.append(
            action="message", decision="allow",
            details={"msg_id": msg.msg_id, "to": recipient.name,
                      "kind": kind, "tags": context_tags},
            reason="outgoing message",
        )

        if not self._verify_message(msg):
            recipient.audit.append(
                action="message", decision="deny",
                details={"msg_id": msg.msg_id, "kind": kind},
                reason="signature verification failed",
            )
            msg.body = {"declined": True, "reason": "bad signature"}
            return msg

        ok, why = recipient.consents(context_tags)
        recipient.audit.append(
            action="message",
            decision="allow" if ok else "deny",
            details={"msg_id": msg.msg_id, "from": sender.name,
                      "kind": kind, "tags": context_tags},
            reason=why,
            links=[{"agent": sender.cert.agent_pubkey,
                     "envelope_head_sig": link["envelope_head_sig"]}],
        )
        if not ok:
            msg.body = {"declined": True, "reason": why}
        return msg
