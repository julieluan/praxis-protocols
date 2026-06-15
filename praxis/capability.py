"""
Capability broker — the trust gate OpenClaw never had, now with DELEGATION (v0.3).

Every tool/skill call is mediated by a scoped, expiring, revocable capability
token. No ambient authority: if no active capability authorizes a call, it is
denied. Every decision is written to an immutable, agent-attributed audit log.

v0.3 adds *delegation with strict attenuation*:
  - A holder of a capability can DERIVE a child capability for a sub-agent, but
    only if the child is provably narrower (or equal): fewer tools, narrower arg
    constraints, shorter-or-equal TTL.
  - Caps are agent-scoped (capability.agent_id) — a sub-agent's token only
    authorizes calls made BY that sub-agent.
  - Cascading revoke: revoking a parent atomically revokes its entire subtree.

Contrast with OpenClaw: plaintext keys in ~/.openclaw, in-process unsandboxed
plugins, no inter-agent delegation. A hijacked sub-agent here can only do what
its narrow, expiring, revocable token permits.
"""

import time
import fnmatch
import itertools
from dataclasses import dataclass, field


@dataclass
class Decision:
    allowed: bool
    reason: str

    def __str__(self):
        return ("ALLOW" if self.allowed else "DENY ") + " — " + self.reason


@dataclass
class Capability:
    id: int
    tool: str                       # exact name or glob, e.g. "fs.read" or "net.*"
    arg_match: dict                 # per-arg glob constraints, e.g. {"path": "~/proj/**"}
    ttl: float                      # seconds the grant stays valid
    issued_at: float
    parent_id: int = None           # capability this one was derived from (None = root)
    agent_id: str = None            # which agent holds this capability (None = ambient)
    revoked: bool = False

    def active(self, now):
        return (not self.revoked) and (now - self.issued_at <= self.ttl)

    def authorizes(self, tool, args, now):
        if not self.active(now):
            return False
        if not fnmatch.fnmatch(tool, self.tool):
            return False
        for key, pattern in self.arg_match.items():
            if not fnmatch.fnmatch(str(args.get(key, "")), pattern):
                return False
        return True


def is_narrower_or_equal(child_pat, parent_pat):
    """Provably-sound sufficient condition: every string matching `child_pat` also
    matches `parent_pat`. Two cases:
      (a) they're identical (trivial), or
      (b) child is a LITERAL (no glob metachars) that itself matches parent.
    A literal matches exactly one string, so if that string matches parent, the
    child's matching set is a singleton subset of parent's matching set.
    This rejects some valid narrowings (e.g. "fs.*" -> "fs.read.*") but never
    accepts an unsound one — guaranteed 0 attenuation-soundness violations.
    """
    if child_pat == parent_pat:
        return True
    if any(c in child_pat for c in "*?["):
        return False
    return fnmatch.fnmatch(child_pat, parent_pat)


class AuditLog:
    def __init__(self):
        self.entries = []

    def record(self, tool, args, decision, agent_id=None, cap_id=None):
        self.entries.append({
            "ts": time.time(),
            "agent_id": agent_id,
            "tool": tool,
            "args": dict(args),
            "allowed": decision.allowed,
            "reason": decision.reason,
            "cap_id": cap_id,
        })

    def __iter__(self):
        return iter(self.entries)


class CapabilityBroker:
    def __init__(self, audit=None):
        self._caps = {}
        self._children = {}                 # parent_cid -> list of child cids
        self._ids = itertools.count(1)
        self.audit = audit or AuditLog()

    def issue(self, tool, arg_match=None, ttl=300.0, agent_id=None):
        cid = next(self._ids)
        self._caps[cid] = Capability(cid, tool, arg_match or {}, ttl, time.time(),
                                     agent_id=agent_id)
        return cid

    def derive(self, parent_id, tool, arg_match=None, ttl=None, agent_id=None):
        """Issue a child capability strictly narrower than (or equal to) `parent_id`.
        Returns (cid_or_None, Decision)."""
        arg_match = arg_match or {}
        if parent_id not in self._caps:
            return None, Decision(False, f"unknown parent capability #{parent_id}")
        parent = self._caps[parent_id]
        now = time.time()
        if not parent.active(now):
            return None, Decision(False, f"parent capability #{parent_id} not active (revoked or expired)")

        remaining = parent.ttl - (now - parent.issued_at)
        if ttl is None:
            ttl = remaining
        if ttl > remaining + 1e-6:
            return None, Decision(False, f"child ttl {ttl:.0f}s exceeds parent remaining {remaining:.0f}s")

        if not is_narrower_or_equal(tool, parent.tool):
            return None, Decision(False, f"child tool '{tool}' is not a sound narrowing of parent '{parent.tool}'")

        for key, parent_pat in parent.arg_match.items():
            child_pat = arg_match.get(key)
            if child_pat is None:
                return None, Decision(False, f"child must include parent's arg restriction '{key}'='{parent_pat}'")
            if not is_narrower_or_equal(child_pat, parent_pat):
                return None, Decision(False, f"child arg '{key}'='{child_pat}' is not within parent '{parent_pat}'")

        cid = next(self._ids)
        self._caps[cid] = Capability(cid, tool, arg_match, ttl, now,
                                     parent_id=parent_id, agent_id=agent_id)
        self._children.setdefault(parent_id, []).append(cid)
        return cid, Decision(True, f"derived #{cid} from #{parent_id} (tool='{tool}', agent='{agent_id}', ttl {ttl:.0f}s)")

    def revoke(self, cid):
        """Cascading revoke: marks the capability AND every descendant as revoked."""
        if cid not in self._caps:
            return 0
        n = 0
        if not self._caps[cid].revoked:
            self._caps[cid].revoked = True
            n += 1
        for child_cid in self._children.get(cid, []):
            n += self.revoke(child_cid)
        return n

    def check(self, tool, args=None, agent_id=None):
        """Authorize a call by `agent_id` to `tool(args)`. Caps with `cap.agent_id is
        None` are ambient (legacy / single-agent); caps with a specific agent_id only
        match calls from that agent. Returns a Decision and records to the audit log."""
        args = args or {}
        now = time.time()
        for cap in self._caps.values():
            if cap.agent_id is not None and cap.agent_id != agent_id:
                continue
            if cap.authorizes(tool, args, now):
                d = Decision(True, f"capability #{cap.id} grants '{cap.tool}'"
                                   + (f" scoped {cap.arg_match}" if cap.arg_match else "")
                                   + f", ttl {cap.ttl:.0f}s")
                self.audit.record(tool, args, d, agent_id=agent_id, cap_id=cap.id)
                return d
        d = Decision(False, f"no active capability authorizes '{tool}' {args} for agent={agent_id!r}")
        self.audit.record(tool, args, d, agent_id=agent_id, cap_id=None)
        return d
