"""
Praxis MCP server (Praxis v0.10).

Speaks the Model Context Protocol (JSON-RPC 2.0 over stdio) so any MCP client —
Claude Code, Claude Desktop, custom hosts — can call Praxis's differentiating
primitives directly:

  - praxis_issue_capability      issue a scoped/expiring capability token
  - praxis_check_capability      gate a call through the broker
  - praxis_load_skill            sign-verify + scan + sandbox-scope a skill
  - praxis_apprentice_plan       run the local apprentice (free, no LLM call)
  - praxis_audit_log             read the signed audit trail
  - praxis_derive_capability     attenuated delegation (v0.3)

This is the interop move: don't reinvent Claude Skills, plug Praxis into MCP
(which Anthropic donated to the Linux Foundation in Dec 2025 and whose 2026-07
spec is gaining delegation chains). Any Claude Code user can:

    claude mcp add praxis -- python3 -m praxis.mcp_server

and instantly get Praxis's governor / attenuated tokens / apprentice on top of
whatever else they're running. No need to adopt the whole Praxis framework.

Pure Python stdlib. No external MCP package dependency — the protocol is just
line-delimited JSON-RPC.
"""

import sys
import os
import json
import time

from praxis.capability import CapabilityBroker, AuditLog
from praxis.registry import Registry, Skill
from praxis.apprentice import Apprentice
from praxis.persistence import load_apprentice, save_apprentice, DEFAULT_KEY


PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "praxis", "version": "0.12.0"}


# ---- tool schemas (MCP `tools/list` output) ---------------------------------
TOOLS = [
    {
        "name": "praxis_issue_capability",
        "description": "Issue a new capability token. The caller becomes the owner; the broker enforces the scope, ttl, and revocation downstream.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "tool": {"type": "string", "description": "Tool name or glob (e.g. 'net.smtp', 'fs.*')."},
                "arg_match": {"type": "object", "description": "Per-arg glob constraints (e.g. {\"path\": \"/proj/*\"})."},
                "ttl": {"type": "number", "default": 300, "description": "Seconds the token stays valid."},
                "agent_id": {"type": "string", "description": "Owner. None = ambient (legacy)."}
            },
            "required": ["tool"]
        },
    },
    {
        "name": "praxis_check_capability",
        "description": "Check whether the current capability set authorizes a specific (tool, args) call. Records to audit.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "tool": {"type": "string"},
                "args": {"type": "object", "default": {}},
                "agent_id": {"type": "string"}
            },
            "required": ["tool"]
        },
    },
    {
        "name": "praxis_derive_capability",
        "description": "Derive a child capability strictly narrower than a parent (v0.3 attenuated delegation). Returns the child id if the narrowing is sound, else an explanation.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "parent_id": {"type": "integer"},
                "tool": {"type": "string"},
                "arg_match": {"type": "object"},
                "ttl": {"type": "number"},
                "agent_id": {"type": "string"}
            },
            "required": ["parent_id", "tool"]
        },
    },
    {
        "name": "praxis_load_skill",
        "description": "Verify signature + scan for malicious patterns + apply sandbox scope. Returns ALLOW/DENY with the full reason chain.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "action": {"type": "string"},
                "declared_caps": {"type": "array", "items": {"type": "string"}},
                "signature": {"type": "string"}
            },
            "required": ["name", "action", "signature"]
        },
    },
    {
        "name": "praxis_apprentice_plan",
        "description": "Run the local Apprentice (v0.9 distilled classifier) on a task. Free, no LLM call. Returns its predicted tool, confidence, and full distribution.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "task": {"type": "string"}
            },
            "required": ["task"]
        },
    },
    {
        "name": "praxis_apprentice_teach",
        "description": "Train the Apprentice with a (task, true_tool) pair. Use this to give it ground-truth labels (e.g. from your LLM planner) so it learns over time.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "task": {"type": "string"},
                "true_tool": {"type": "string"}
            },
            "required": ["task", "true_tool"]
        },
    },
    {
        "name": "praxis_audit_log",
        "description": "Read the signed audit trail (last `limit` entries). Use to verify what your agent did and under whose capability.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "limit": {"type": "integer", "default": 20}
            }
        },
    },
]


# ---- the server ------------------------------------------------------------
class PraxisMCPServer:
    def __init__(self):
        self.audit = AuditLog()
        self.broker = CapabilityBroker(self.audit)
        self.registry = Registry(self.broker)
        # v0.11 — load persistent apprentice from PRAXIS_APPRENTICE_STATE if set.
        # Anything written by praxis.persist_demo or a previous server session is
        # picked up automatically. Quietly falls back to a fresh apprentice if the
        # file is missing or signature verification fails.
        self.state_path = os.environ.get("PRAXIS_APPRENTICE_STATE")
        self.apprentice = self._load_or_new()
        self.started_at = time.time()

    def _load_or_new(self):
        if self.state_path and os.path.exists(self.state_path):
            try:
                a = load_apprentice(self.state_path, verify_key=DEFAULT_KEY)
                sys.stderr.write(f"praxis-mcp: loaded apprentice from {self.state_path} "
                                 f"(n_updates={a.n_updates}, classes={sorted(a.classes_seen)})\n")
                return a
            except Exception as e:
                sys.stderr.write(f"praxis-mcp: refused stale state ({e}); starting fresh\n")
        return Apprentice()

    def _persist(self):
        if self.state_path:
            try:
                save_apprentice(self.apprentice, self.state_path, key=DEFAULT_KEY)
            except Exception as e:
                sys.stderr.write(f"praxis-mcp: persist failed: {e}\n")

    # ---- protocol dispatch -------------------------------------------------
    def handle(self, msg):
        method = msg.get("method") or ""
        msg_id = msg.get("id")
        params = msg.get("params") or {}
        if method.startswith("notifications/"):
            return None                            # MCP notifications get no response
        try:
            if method == "initialize":
                return self._ok(msg_id, self._initialize(params))
            if method == "tools/list":
                return self._ok(msg_id, {"tools": TOOLS})
            if method == "tools/call":
                name = params.get("name")
                args = params.get("arguments") or {}
                result = self._call_tool(name, args)
                return self._ok(msg_id, {
                    "content": [{"type": "text", "text": json.dumps(result, indent=2)}],
                    "isError": result.get("ok") is False,
                })
            return self._err(msg_id, -32601, f"method not found: {method}")
        except Exception as e:
            return self._err(msg_id, -32603, f"internal error: {type(e).__name__}: {e}")

    def _ok(self, msg_id, result):
        return {"jsonrpc": "2.0", "id": msg_id, "result": result}

    def _err(self, msg_id, code, message):
        return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}

    def _initialize(self, params):
        return {
            "protocolVersion": PROTOCOL_VERSION,
            "serverInfo": SERVER_INFO,
            "capabilities": {"tools": {"listChanged": False}},
        }

    # ---- tool dispatch -----------------------------------------------------
    def _call_tool(self, name, args):
        handlers = {
            "praxis_issue_capability":   self._issue,
            "praxis_check_capability":   self._check,
            "praxis_derive_capability":  self._derive,
            "praxis_load_skill":         self._load_skill,
            "praxis_apprentice_plan":    self._apprentice_plan,
            "praxis_apprentice_teach":   self._apprentice_teach,
            "praxis_audit_log":          self._audit,
        }
        h = handlers.get(name)
        if h is None:
            return {"ok": False, "error": f"unknown tool: {name}"}
        return h(args)

    # ---- tool implementations ---------------------------------------------
    def _issue(self, a):
        cid = self.broker.issue(
            tool=a["tool"],
            arg_match=a.get("arg_match") or {},
            ttl=float(a.get("ttl", 300.0)),
            agent_id=a.get("agent_id"),
        )
        return {"ok": True, "capability_id": cid,
                "summary": f"issued #{cid} for tool='{a['tool']}'"}

    def _check(self, a):
        d = self.broker.check(
            tool=a["tool"],
            args=a.get("args") or {},
            agent_id=a.get("agent_id"),
        )
        return {"ok": True, "allowed": d.allowed, "reason": d.reason}

    def _derive(self, a):
        cid, d = self.broker.derive(
            parent_id=a["parent_id"],
            tool=a["tool"],
            arg_match=a.get("arg_match") or {},
            ttl=a.get("ttl"),
            agent_id=a.get("agent_id"),
        )
        return {"ok": cid is not None, "capability_id": cid,
                "allowed": d.allowed, "reason": d.reason}

    def _load_skill(self, a):
        skill = Skill(
            name=a["name"],
            action=a["action"],
            declared_caps=list(a.get("declared_caps") or []),
            signature=a.get("signature", ""),
        )
        d = self.registry.load(skill)
        return {"ok": d.allowed, "allowed": d.allowed, "reason": d.reason,
                "skill_name": a["name"]}

    def _apprentice_plan(self, a):
        tool_hat, conf, dist = self.apprentice.predict(a["task"])
        return {"ok": True, "predicted_tool": tool_hat,
                "confidence": round(conf, 4),
                "distribution": {k: round(v, 4) for k, v in dist.items()},
                "classes_seen": sorted(self.apprentice.classes_seen),
                "updates": self.apprentice.n_updates}

    def _apprentice_teach(self, a):
        self.apprentice.update(a["task"], a["true_tool"])
        self._persist()                                       # v0.11 — auto-save after every teach
        return {"ok": True,
                "classes_seen": sorted(self.apprentice.classes_seen),
                "updates": self.apprentice.n_updates,
                "persisted_to": self.state_path}

    def _audit(self, a):
        n = int(a.get("limit", 20))
        entries = list(self.audit)[-n:]
        return {"ok": True, "entries": entries, "total": len(list(self.audit))}


def run():
    server = PraxisMCPServer()
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError as e:
            sys.stderr.write(f"praxis-mcp: bad JSON: {e}\n"); sys.stderr.flush()
            continue
        response = server.handle(msg)
        if response is None:
            continue
        sys.stdout.write(json.dumps(response) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    run()
