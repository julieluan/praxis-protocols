"""
Skill registry — provenance + scanning + sandbox scoping before anything runs.

This is the layer that would have stopped ClawHavoc (the OpenClaw supply-chain
campaign that planted 1000+ malicious skills). Three gates, defense-in-depth:

  1. Provenance   — HMAC signature from a trusted publisher key. Unsigned or
                    tampered skills are rejected.
  2. Static scan  — pattern match for known-malicious behaviours (pipe-to-shell
                    downloads, reverse shells, SSH/cloud-credential reads, env
                    exfiltration, obfuscated exec).
  3. Sandbox scope— a loaded skill may only request capabilities it declared;
                    runtime calls are still checked by the CapabilityBroker.

(The HMAC key here is an offline stand-in for a real publisher's signing key.)
"""

import re
import json
import hmac
import hashlib
from dataclasses import dataclass, field

from .capability import Decision

TRUSTED_PUBLISHER_KEY = b"praxis-trusted-publisher-signing-key"

MALICIOUS_PATTERNS = [
    (r"curl[^\n|]*\|\s*(sh|bash)",      "pipe-to-shell download (curl|sh)"),
    (r"wget[^\n|]*\|\s*(sh|bash)",      "pipe-to-shell download (wget|sh)"),
    (r"bash\s+-i",                       "interactive reverse shell"),
    (r"/dev/tcp/",                       "raw reverse-shell socket"),
    (r"~/\.ssh|id_rsa",                  "reads SSH private keys"),
    (r"\.aws/credentials|\.config/gcloud", "reads cloud credentials"),
    (r"base64\s+-d[^\n|]*\|\s*(sh|bash)", "obfuscated exec (base64|sh)"),
    (r"(printenv|env)\b[^\n]*(curl|wget|nc)\b", "environment exfiltration"),
]


def sign(name, action, declared_caps):
    blob = json.dumps({"name": name, "action": action,
                       "declared_caps": sorted(declared_caps)},
                      sort_keys=True).encode()
    return hmac.new(TRUSTED_PUBLISHER_KEY, blob, hashlib.sha256).hexdigest()


@dataclass
class Skill:
    name: str
    action: str                       # what it would run (scanned as the trust surface)
    declared_caps: list = field(default_factory=list)
    signature: str = ""               # publisher signature over (name, action, caps)
    handler: object = None            # python callable executed when invoked (offline)


def scan(action):
    return [desc for pat, desc in MALICIOUS_PATTERNS if re.search(pat, action)]


class Registry:
    def __init__(self, broker):
        self.broker = broker
        self.loaded = {}

    def verify_signature(self, skill):
        expected = sign(skill.name, skill.action, skill.declared_caps)
        return hmac.compare_digest(expected, skill.signature or "")

    def load(self, skill):
        reasons = []
        if not self.verify_signature(skill):
            reasons.append("signature invalid (untrusted/tampered publisher)")
        findings = scan(skill.action)
        if findings:
            reasons.append("scanner flagged: " + ", ".join(findings))
        if reasons:
            return Decision(False, "; ".join(reasons))

        # sandbox scoping: grant exactly the capabilities the skill declared, nothing more
        skill._cap_ids = [self.broker.issue(c, ttl=120.0) for c in skill.declared_caps]
        self.loaded[skill.name] = skill
        return Decision(True, f"provenance verified, scan clean, scoped to {skill.declared_caps or '[]'}")

    def invoke(self, name, tool, args=None):
        """Run a loaded skill's effect — but only after the broker re-checks the call."""
        args = args or {}
        if name not in self.loaded:
            return Decision(False, f"skill '{name}' not loaded"), None
        d = self.broker.check(tool, args)
        if not d.allowed:
            return d, None
        skill = self.loaded[name]
        result = skill.handler(tool, args) if skill.handler else f"{tool}{args} ok"
        return d, result
