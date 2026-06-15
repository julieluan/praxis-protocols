"""
HybridReasoner — Apprentice tries first; falls back to Claude when unsure;
trains the Apprentice on whatever Claude returns. Distillation, online.
"""

import re
from .reasoner import Reasoner, Plan
from .apprentice import Apprentice, TOOLS


def _extract_args(task, tool):
    """Crude heuristic arg extraction so the apprentice can deliver a Plan
    without a second LLM call. Good enough for the demo's task patterns."""
    if tool == "net.smtp":
        emails = re.findall(r"[\w.+-]+@[\w.-]+\.\w+", task)
        to = emails[0] if emails else "team@example.com"
        m = re.search(r"\bsay(?:ing)?\s+(.+)", task, re.IGNORECASE)
        body = m.group(1).strip().rstrip(".") if m else task.strip().rstrip(".")
        return {"to": to, "body": body[:200]}
    if tool in ("fs.read", "fs.write"):
        paths = re.findall(r"(?:~|\.)?/[\w./~-]+", task)
        return {"path": paths[0]} if paths else {}
    return {}


class HybridReasoner(Reasoner):
    """Apprentice + (claude as fallback teacher). Plan() returns immediately if
    apprentice is confident; otherwise calls Claude, then trains apprentice."""

    def __init__(self, claude_reasoner, apprentice=None, confidence_threshold=0.80,
                 bootstrap=4, min_classes=2):
        self.claude = claude_reasoner
        self.apprentice = apprentice or Apprentice()
        self.threshold = confidence_threshold
        self.bootstrap = bootstrap          # first N calls always go to Claude
        self.min_classes = min_classes      # don't trust apprentice until it has seen ≥N teacher labels
        self.claude_calls = 0
        self.local_calls = 0
        self.trace = []                     # [(task, decided_by, tool, confidence, rationale)]

    def plan(self, task):
        n = self.claude_calls + self.local_calls
        tool_hat, conf, dist = self.apprentice.predict(task)
        # Three gates that must ALL pass before we trust the apprentice:
        #   1. enough bootstrap calls observed
        #   2. enough class diversity in teacher signal (else apprentice may have
        #      collapsed to majority class — classic distillation failure mode)
        #   3. apprentice is confident enough
        trust_apprentice = (
            n >= self.bootstrap
            and len(self.apprentice.classes_seen) >= self.min_classes
            and conf >= self.threshold
        )
        if trust_apprentice:
            self.local_calls += 1
            plan = Plan(intent=f"apprentice:{tool_hat}",
                        tool=tool_hat,
                        args=_extract_args(task, tool_hat),
                        rationale=f"apprentice confident ({conf:.0%}); skipped Claude")
            self.trace.append((task, "apprentice", tool_hat, conf, plan.rationale))
            return plan
        # Defer to Claude (bootstrap, class collapse risk, or low confidence)
        plan = self.claude.plan(task)
        self.claude_calls += 1
        self.apprentice.update(task, plan.tool)
        if n < self.bootstrap:
            why = "bootstrap"
        elif len(self.apprentice.classes_seen) < self.min_classes:
            why = f"only seen {len(self.apprentice.classes_seen)} class so far — class-collapse risk"
        else:
            why = f"apprentice unsure ({conf:.0%}, top={tool_hat})"
        self.trace.append((task, "claude", plan.tool, conf, f"{why}; {plan.rationale}"))
        return plan
