"""
Tamper-evident append-only audit log.

Each entry is one JSON line with:
  ts, agent, tool, args, verdict, rule, reason, prev_sig, sig

`sig` is HMAC-SHA256 over `prev_sig || entry_without_sig`. So any later
modification to a past line invalidates every subsequent signature — the chain
breaks. `shield audit --verify` walks the file and reports the first break.

This is the same primitive Praxis used for SignedCanary (v0.7), pared down to
"append + verify" for the local-disk use case.
"""

import json
import os
import time
import hmac
import hashlib


GENESIS = "0" * 16
DEFAULT_KEY_PATH = "~/.claude-shield/audit.key"


def _key_bytes(path):
    p = os.path.expanduser(path)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    if not os.path.exists(p):
        # generate once, persist; do NOT regenerate later (would invalidate old log)
        with open(p, "wb") as f:
            f.write(os.urandom(32))
        os.chmod(p, 0o600)
    with open(p, "rb") as f:
        return f.read()


class AuditLog:
    def __init__(self, log_path="~/.claude-shield/audit.jsonl",
                 key_path=DEFAULT_KEY_PATH):
        self.log_path = os.path.expanduser(log_path)
        self.key = _key_bytes(key_path)
        os.makedirs(os.path.dirname(self.log_path), exist_ok=True)

    # ---- write ------------------------------------------------------------
    def _last_sig(self):
        try:
            with open(self.log_path, "rb") as f:
                # cheap: read last line
                f.seek(0, os.SEEK_END)
                size = f.tell()
                if size == 0:
                    return GENESIS
                back = min(size, 4096)
                f.seek(size - back)
                tail = f.read(back).decode("utf-8", errors="replace").splitlines()
                for line in reversed(tail):
                    if line.strip():
                        return json.loads(line)["sig"]
        except FileNotFoundError:
            pass
        return GENESIS

    def _sign(self, prev_sig, entry):
        blob = (prev_sig + json.dumps(entry, sort_keys=True)).encode()
        return hmac.new(self.key, blob, hashlib.sha256).hexdigest()[:16]

    def append(self, *, agent=None, tool, args, verdict,
               rule_id="", reason=""):
        prev = self._last_sig()
        entry = {
            "ts": time.time(),
            "agent": agent or "claude-code",
            "tool": tool,
            "args": args,
            "verdict": verdict,
            "rule": rule_id,
            "reason": reason,
            "prev_sig": prev,
        }
        entry["sig"] = self._sign(prev, entry)
        with open(self.log_path, "a") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        return entry

    # ---- read / verify ---------------------------------------------------
    def tail(self, n=20):
        if not os.path.exists(self.log_path):
            return []
        with open(self.log_path) as f:
            lines = f.readlines()
        out = []
        for line in lines[-n:]:
            line = line.strip()
            if line:
                try:
                    out.append(json.loads(line))
                except Exception:
                    pass
        return out

    def verify(self):
        """Walk the log; return (ok, first_bad_lineno_or_None, detail)."""
        if not os.path.exists(self.log_path):
            return True, None, "log file does not exist (empty)"
        prev = GENESIS
        with open(self.log_path) as f:
            for i, line in enumerate(f, 1):
                line = line.strip()
                if not line:
                    continue
                try:
                    entry = json.loads(line)
                except json.JSONDecodeError:
                    return False, i, "malformed JSON"
                sig = entry.pop("sig", None)
                if entry.get("prev_sig") != prev:
                    return False, i, "prev_sig does not match previous line's sig"
                expected = self._sign(prev, entry)
                if not hmac.compare_digest(expected, sig or ""):
                    return False, i, "signature mismatch — entry was tampered with"
                prev = sig
        return True, None, "ok"
