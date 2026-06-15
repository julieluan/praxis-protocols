"""
Reasoner — the model-agnostic seam.

The orchestrator only depends on this interface, so the brain is pluggable:
swap MockReasoner for a Claude/OpenAI/local-model backend with no other change.
The offline MockReasoner is a deterministic rule-based stand-in so the whole
architecture runs anywhere, today, with zero dependencies and zero keys.
"""

from dataclasses import dataclass, field


@dataclass
class Plan:
    intent: str
    tool: str
    args: dict = field(default_factory=dict)
    rationale: str = ""


class Reasoner:
    """Interface: plan(task) -> Plan."""
    def plan(self, task):                       # pragma: no cover
        raise NotImplementedError


class MockReasoner(Reasoner):
    """Offline stand-in for an LLM. A real backend would generate the same Plan."""
    def plan(self, task):
        t = task.lower()
        if any(w in t for w in ("email", "mail", "summary", "notify")):
            return Plan(
                intent="send_mail",
                tool="net.smtp",
                args={"to": "team@example.com", "body": "weekly summary"},
                rationale="task needs to send a message -> acquire a mailer skill, use net.smtp",
            )
        return Plan(intent="unknown", tool="noop", args={},
                    rationale="no matching capability for this task")
