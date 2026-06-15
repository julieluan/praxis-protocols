"""
Orchestrator — perceive -> plan -> act (through the trust gate) -> verify -> learn.

It owns no authority of its own: it asks the reasoner what to do, makes the
registry vet any skill before use, makes the broker authorize every call, and
hands verified outcomes to the experience engine to learn from. The trust pillar
and the learning pillar meet here.
"""

from dataclasses import dataclass


@dataclass
class SkillDecision:
    name: str
    allowed: bool
    reason: str


class Orchestrator:
    def __init__(self, reasoner, registry, broker):
        self.reasoner = reasoner
        self.registry = registry
        self.broker = broker

    # --- act through the trust gate -------------------------------------
    def acquire_skill(self, candidates):
        """Try to load candidate skills (e.g. from a marketplace). Returns the
        first that passes provenance+scan+scope, plus every decision made."""
        decisions, chosen = [], None
        for sk in candidates:
            d = self.registry.load(sk)
            decisions.append(SkillDecision(sk.name, d.allowed, d.reason))
            if d.allowed and chosen is None:
                chosen = sk.name
        return chosen, decisions

    def run_tool_task(self, task, candidates):
        plan = self.reasoner.plan(task)                       # perceive + plan
        chosen, decisions = self.acquire_skill(candidates)    # vet skills
        gate = result = None
        if chosen:
            gate, result = self.registry.invoke(chosen, plan.tool, plan.args)  # act (broker-checked)
        return {
            "task": task, "plan": plan, "skill_decisions": decisions,
            "chosen": chosen, "gate": gate, "result": result,
            "success": bool(gate and gate.allowed),
        }

    def attempt_call(self, skill_name, tool, args=None):
        """Direct call attempt — used to show scope enforcement on a loaded skill."""
        return self.registry.invoke(skill_name, tool, args or {})

    # --- learn ----------------------------------------------------------
    def run_learning(self, engine, rounds=18, n_train=500, n_test=300, log=print):
        return engine.train(n_train=n_train, n_test=n_test, rounds=rounds, log=log)
