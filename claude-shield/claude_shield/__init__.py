"""
claude-shield — a tiny safety/audit layer for Claude Code.

Sits in front of Claude Code's tool execution as a PreToolUse hook. Every tool
call is matched against a small policy of known-dangerous patterns (SSH key
reads, pipe-to-shell downloads, env exfiltration, cloud credential reads).
Matches get BLOCKED; everything is appended to an HMAC-signed audit log.

  shield install   — wires this into ~/.claude/settings.json
  shield demo      — runs a fake prompt-injected session, shows what gets blocked
  shield audit     — lists the last N tool calls Claude actually made / tried
  shield rules     — opens the policy file in your editor

~500 lines, pure Python stdlib, no API key needed.
"""

__version__ = "0.1.0"

from .policy import Policy, Decision, default_policy
from .audit import AuditLog
