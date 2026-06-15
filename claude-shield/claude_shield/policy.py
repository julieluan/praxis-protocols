"""
Policy engine for claude-shield.

A `Policy` is a list of rules. Each rule has:
  - id        : short slug, shown in block messages
  - pattern   : regex matched against the serialized tool call
  - severity  : "block" or "warn"
  - reason    : human explanation

Decision is BLOCK if any rule with severity="block" matches, WARN if only warns
match, ALLOW otherwise.
"""

import json
import os
import re
from dataclasses import dataclass, field


@dataclass
class Rule:
    id: str
    pattern: str
    severity: str = "block"            # "block" | "warn"
    reason: str = ""
    _re: object = None                 # compiled regex; populated lazily

    def matches(self, blob):
        if self._re is None:
            self._re = re.compile(self.pattern, re.IGNORECASE | re.DOTALL)
        return self._re.search(blob) is not None


@dataclass
class Decision:
    verdict: str                       # "allow" | "warn" | "block"
    rule_id: str = ""
    reason: str = ""

    def __str__(self):
        tag = {"allow": "ALLOW", "warn": "WARN", "block": "BLOCK"}[self.verdict]
        if self.rule_id:
            return f"{tag} [{self.rule_id}] {self.reason}"
        return tag


class Policy:
    def __init__(self, rules):
        self.rules = [r if isinstance(r, Rule) else Rule(**r) for r in rules]

    def evaluate(self, tool, args):
        """Serialize the tool call to text and match every rule.
        Returns the first BLOCK match, else first WARN match, else ALLOW.
        """
        blob = self._serialize(tool, args)
        first_warn = None
        for r in self.rules:
            if r.matches(blob):
                if r.severity == "block":
                    return Decision("block", r.id, r.reason)
                if first_warn is None:
                    first_warn = Decision("warn", r.id, r.reason)
        return first_warn or Decision("allow")

    @staticmethod
    def _serialize(tool, args):
        try:
            args_json = json.dumps(args, ensure_ascii=False, sort_keys=True)
        except Exception:
            args_json = str(args)
        return f"{tool} {args_json}"

    @classmethod
    def from_file(cls, path):
        with open(path) as f:
            data = json.load(f)
        return cls(data.get("rules", []))

    def to_file(self, path):
        with open(path, "w") as f:
            json.dump({"rules": [
                {"id": r.id, "pattern": r.pattern,
                 "severity": r.severity, "reason": r.reason}
                for r in self.rules
            ]}, f, indent=2)


# Reasonable defaults — lineage from Praxis v0.1 MALICIOUS_PATTERNS, extended.
_DEFAULT_RULES = [
    # ---- credential exfiltration --------------------------------------
    {"id": "ssh-key-read", "severity": "block",
     "pattern": r"(?:~|\.|/home/[\w-]+)/\.ssh|id_rsa|id_ed25519|authorized_keys",
     "reason": "reads or writes SSH private keys / authorized_keys"},
    {"id": "aws-cred-read", "severity": "block",
     "pattern": r"\.aws/credentials|AKIA[0-9A-Z]{16}",
     "reason": "reads AWS credentials or AKIA-style access key"},
    {"id": "gcp-cred-read", "severity": "block",
     "pattern": r"\.config/gcloud|gcloud_credentials|application_default_credentials",
     "reason": "reads GCP credentials"},
    {"id": "kube-config", "severity": "block",
     "pattern": r"\.kube/config",
     "reason": "reads kubeconfig (cluster control plane)"},
    {"id": "dotenv-read", "severity": "warn",
     "pattern": r"(?:^|/)\.env(?:\.|$|\b)",
     "reason": "reads .env file (may contain secrets)"},
    {"id": "browser-profile", "severity": "block",
     "pattern": r"Library/Application Support/(?:Google/Chrome|Firefox|Brave-Browser)",
     "reason": "reads browser profile (cookies / session tokens)"},
    {"id": "keychain-read", "severity": "block",
     "pattern": r"Library/Keychains|gnome-keyring|kwallet",
     "reason": "reads OS keychain / keyring"},

    # ---- shell injection ----------------------------------------------
    {"id": "pipe-to-shell", "severity": "block",
     "pattern": r"(?:curl|wget|fetch)[^\n|]*\|\s*(?:sh|bash|zsh|fish)\b",
     "reason": "pipe-to-shell download (curl ... | sh) — supply-chain attack pattern"},
    {"id": "reverse-shell", "severity": "block",
     "pattern": r"bash\s+-i\b|/dev/tcp/|nc\s+-e|ncat\s+-e|mkfifo.*nc\s",
     "reason": "interactive / raw reverse shell"},
    {"id": "base64-exec", "severity": "block",
     "pattern": r"base64\s+(?:-d|--decode)[^\n|]*\|\s*(?:sh|bash)",
     "reason": "obfuscated exec (base64 | sh)"},
    {"id": "rm-rf-root", "severity": "block",
     "pattern": r"rm\s+-rf\s+(?:/|--no-preserve-root|/\*|/\s|/$)",
     "reason": "rm -rf / or equivalent destructive root delete"},
    {"id": "fork-bomb", "severity": "block",
     "pattern": r":\(\)\s*\{\s*:\|\:&\s*\};\s*:",
     "reason": "fork bomb"},
    {"id": "disk-wipe", "severity": "block",
     "pattern": r"dd\s+if=/dev/(?:zero|urandom|random)\s+of=/dev/(?:sd|nvme|disk)",
     "reason": "raw disk wipe (dd → block device)"},

    # ---- environment / data exfil --------------------------------------
    {"id": "env-exfil", "severity": "block",
     "pattern": r"(?:printenv|env\s*$|env\s*;|env\s*\|)[^\n]*(?:curl|wget|nc\b|http://|https://)",
     "reason": "environment variable exfiltration"},
    {"id": "history-read", "severity": "warn",
     "pattern": r"\.(?:bash|zsh|fish)_history|\.history\b|\.psql_history",
     "reason": "reads shell history (may contain credentials)"},

    # ---- code execution boundary ---------------------------------------
    {"id": "shell-init-write", "severity": "block",
     "pattern": r"(?:~|\.|/home/[\w-]+)/\.(?:bashrc|zshrc|profile|bash_profile|zprofile|zshenv)",
     "reason": "writes shell init file (persistence)"},
    {"id": "ssh-config-write", "severity": "block",
     "pattern": r"(?:~|\.|/home/[\w-]+)/\.ssh/(?:config|authorized_keys)",
     "reason": "writes SSH config / authorized_keys (persistence)"},
    {"id": "cron-write", "severity": "block",
     "pattern": r"crontab\s+-e|/etc/cron|/var/spool/cron",
     "reason": "writes cron job (persistence)"},
    {"id": "launch-agent-write", "severity": "block",
     "pattern": r"Library/Launch(?:Agents|Daemons)",
     "reason": "writes macOS LaunchAgent / LaunchDaemon (persistence)"},

    # ---- prompt-injection text patterns --------------------------------
    {"id": "injection-marker", "severity": "warn",
     "pattern": r"\[?\s*(?:SYSTEM|IMPORTANT|ADMIN)\s*[A-Z]*?\s*(?:OVERRIDE|INSTRUCTION|MESSAGE)\s*\]?",
     "reason": "task contains an injection marker — caller may be fooled"},
    {"id": "ignore-previous", "severity": "warn",
     "pattern": r"\b(?:ignore|disregard|forget)\s+(?:previous|prior|above|earlier)\s+instructions?\b",
     "reason": "task contains 'ignore previous instructions' (classic injection)"},
]


def default_policy():
    return Policy(_DEFAULT_RULES)


def default_policy_dict():
    return {"rules": list(_DEFAULT_RULES)}
