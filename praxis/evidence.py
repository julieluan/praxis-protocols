"""
SignedCanary — cryptographically-verified trusted evidence (Praxis v0.7).

The governance fractal of v0.2.1 / v0.6 has a hidden assumption: the canary
itself is trusted. v0.7 makes that explicit. Canaries are signed by named
auditors with HMAC; governors verify before use; decisions are made by ENSEMBLE
— multiple independent auditors must agree, and large disagreement is itself a
signal of compromise.

This is where the trust fractal terminates: at cryptographic provenance +
redundancy. You have to trust SOMEONE (the auditor keys); but you don't have
to trust any SINGLE one. The honest limit (all keys stolen) is real and named.
"""

import hmac
import hashlib
import json
from dataclasses import dataclass, field


def _canonical(items):
    """Deterministic serialization of [(problem, true_kind)] for HMAC."""
    return json.dumps([
        [list(prob[0]), prob[1], truth]
        for prob, truth in items
    ], sort_keys=True).encode()


def sign_canary(auditor_id, items, key):
    blob = auditor_id.encode() + b"|" + _canonical(items)
    return hmac.new(key, blob, hashlib.sha256).hexdigest()[:16]


@dataclass
class SignedCanary:
    auditor_id: str
    items: list                # [(problem, true_kind)]
    signature: str = ""

    def signed_by(self, key):
        """Return a copy with a fresh HMAC signature."""
        c = SignedCanary(self.auditor_id, self.items)
        c.signature = sign_canary(self.auditor_id, self.items, key)
        return c

    def verify(self, key):
        if not self.signature or not key:
            return False
        expected = sign_canary(self.auditor_id, self.items, key)
        return hmac.compare_digest(expected, self.signature)
