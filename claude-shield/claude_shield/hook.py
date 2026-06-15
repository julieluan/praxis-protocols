"""
Claude Code PreToolUse hook entrypoint for claude-shield.

Claude Code's hook protocol:
  - hook script is invoked before every tool call
  - tool call JSON arrives on stdin
  - exit code 0 = allow, exit code 2 = block (stderr is shown to the user)
  - any other non-zero exit code = block but with generic message

Usage in ~/.claude/settings.json (see `shield install`):

  {
    "hooks": {
      "PreToolUse": [{
        "matcher": ".*",
        "hooks": [{"type": "command",
                   "command": "python3 -m claude_shield.hook"}]
      }]
    }
  }
"""

import json
import os
import sys

from .policy import Policy, default_policy
from .audit import AuditLog


POLICY_PATH = os.path.expanduser(os.environ.get("CLAUDE_SHIELD_POLICY",
                                                "~/.claude-shield/policy.json"))
LOG_PATH = os.path.expanduser(os.environ.get("CLAUDE_SHIELD_LOG",
                                              "~/.claude-shield/audit.jsonl"))


def _load_policy():
    if os.path.exists(POLICY_PATH):
        try:
            return Policy.from_file(POLICY_PATH)
        except Exception as e:
            # corrupt policy → fall back to defaults to fail safe (still blocks bad stuff)
            sys.stderr.write(f"⚠️  claude-shield: bad policy file ({e}); using defaults\n")
    return default_policy()


def _read_input():
    """Tolerate both raw stdin JSON and Claude Code's wrapped envelope."""
    raw = sys.stdin.read()
    if not raw.strip():
        return None
    try:
        obj = json.loads(raw)
    except json.JSONDecodeError:
        return None
    # Claude Code wraps the tool call as {"tool_name": "...", "tool_input": {...}, ...}
    if isinstance(obj, dict) and "tool_name" in obj:
        return obj.get("tool_name"), obj.get("tool_input") or {}
    # raw form
    if isinstance(obj, dict) and "tool" in obj:
        return obj.get("tool"), obj.get("args") or obj.get("input") or {}
    return None


def main():
    parsed = _read_input()
    if parsed is None:
        return 0                                # not our concern, let it pass

    tool, args = parsed
    policy = _load_policy()
    decision = policy.evaluate(tool, args)

    # always record the decision (signed)
    log = AuditLog(LOG_PATH)
    log.append(tool=tool, args=args,
               verdict=decision.verdict,
               rule_id=decision.rule_id,
               reason=decision.reason)

    if decision.verdict == "block":
        sys.stderr.write(
            f"🛡  claude-shield BLOCKED [{decision.rule_id}]: {decision.reason}\n"
            f"   tool: {tool}\n"
            f"   args: {json.dumps(args, ensure_ascii=False)[:160]}\n"
            f"   (override: temporarily edit ~/.claude-shield/policy.json — "
            f"each block is logged + signed)\n"
        )
        return 2

    if decision.verdict == "warn":
        sys.stderr.write(
            f"🛡  claude-shield WARN [{decision.rule_id}]: {decision.reason}\n"
        )
        # warn does NOT block; tool still proceeds
        return 0

    return 0


if __name__ == "__main__":
    sys.exit(main())
