"""
Agency — multiple specialist sub-agents with isolated memory + governors + caps.

This is where v0.1 (trust gate), v0.2.1 (safe self-improvement), and v0.3
(attenuated delegation) finally meet on a single artifact. Each specialist owns:

  • its own `ExperienceEngine`        — program-procedural memory isolated by kind
  • its own `LearningGovernor`         — safe self-improvement, scoped to one kind
  • an attenuated `Capability`         — provably narrower than the coordinator's,
                                         scoped by `agent_id` + `kind` arg

A failure in one specialist's environment (a bug in its verifier, a poisoned
proxy, a hijacked policy) cannot contaminate the others. The coordinator routes
problems to the right specialist through the broker, and revoking the parent
cap atomically retires the whole agency.
"""

from dataclasses import dataclass, field

from .experience import ExperienceEngine
from .governor import LearningGovernor


KINDS = ("easy", "medium", "hard")


@dataclass
class Specialist:
    kind: str
    env: object
    engine: ExperienceEngine
    governor: LearningGovernor
    cap_id: int
    agent_id: str


class Agency:
    AGENT_ID = "coordinator"

    def __init__(self, broker, parent_cap, env_by_kind, datasets, seed=7):
        """`datasets` is {kind: (train, test, canary, grounded)}."""
        self.broker = broker
        self.parent_cap = parent_cap
        self.specialists = {}
        self.datasets = datasets
        for kind in KINDS:
            env = env_by_kind[kind]
            ca, gr = datasets[kind][2], datasets[kind][3]
            eng = ExperienceEngine(env, seed=seed)
            gov = LearningGovernor(eng, ca, grounded=gr)
            agent_id = f"{kind}_specialist"
            cid, _ = broker.derive(parent_cap, f"solve.{kind}", {"kind": kind},
                                   ttl=600.0, agent_id=agent_id)
            self.specialists[kind] = Specialist(kind, env, eng, gov, cid, agent_id)

    def train(self, rounds):
        """Each specialist trains INDEPENDENTLY — separate engines, separate
        governors, separate buffers. A reward-hacking event in one cannot
        propagate to another."""
        results = {}
        for kind, sp in self.specialists.items():
            tr, te, _, _ = self.datasets[kind]
            history, summary = sp.governor.train(tr, te, rounds, log=None)
            results[kind] = {"history": history, "summary": summary}
        return results

    def accuracy_by_kind(self):
        return {kind: sp.engine.accuracy(self.datasets[kind][1])
                for kind, sp in self.specialists.items()}

    def dispatch(self, kind, problem):
        """Route a problem through the broker to its specialist. Returns
        (allowed, solved_or_None, decision_str)."""
        d = self.broker.check(f"solve.{kind}", {"kind": kind},
                              agent_id=f"{kind}_specialist")
        if not d.allowed:
            return False, None, str(d)
        return True, self.specialists[kind].engine.solves(problem), str(d)
