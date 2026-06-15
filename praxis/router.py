"""
Router — the coordinator's LEARNED routing policy (Praxis v0.5).

A small per-specialist scoring head (reusing the from-scratch MLP from
experience.py) is updated online from observed outcomes. The router does NOT
know which kind a problem belongs to — it learns to send each new problem to
the specialist most likely to solve it, just by watching what works.

This is the bit Hermes and OpenClaw hard-code as a "skill manifest lookup".
Learning it is the moat: a coordinator that gets better at delegation the more
it observes. The trust layer is unchanged — every dispatch is still mediated by
`broker.check`; the learning is purely about *which* trusted specialist to call.
"""

import random
from dataclasses import dataclass, field

from .experience import Policy


@dataclass
class RouterStats:
    decisions: list = field(default_factory=list)
    cumulative: list = field(default_factory=lambda: [0])


class Router:
    """ε-greedy bandit with a per-arm 4→hidden→1 MLP scoring head trained on
    binary outcomes (solved / not). One online SGD step per pulled arm."""

    def __init__(self, specialist_ids, in_dim=4, hidden=16,
                 lr=0.20, epsilon0=0.6, epsilon_min=0.10, decay=0.99, seed=13):
        self.ids = list(specialist_ids)
        self.rng = random.Random(seed)
        self.scorers = {sid: Policy(in_dim, hidden, self.rng) for sid in self.ids}
        # Symmetric output init — every scorer outputs sigmoid(0)=0.5 regardless of
        # input, so untrained ties are real ties and get random tie-breaks instead
        # of always picking the first arm. Once SGD differentiates the heads, ties
        # vanish and this is a no-op for the rest of life.
        for sid in self.ids:
            self.scorers[sid].w2 = [0.0] * hidden
            self.scorers[sid].b2 = 0.0
        self.lr = lr
        self.eps0 = epsilon0
        self.eps_min = epsilon_min
        self.decay = decay
        self.t = 0
        self.pull_counts = {sid: 0 for sid in self.ids}

    def epsilon(self):
        return max(self.eps_min, self.eps0 * (self.decay ** self.t))

    @staticmethod
    def features(problem):
        """Problem-level features the router observes. NOTE: kind is NOT visible,
        but n = len(nums) IS — the router can learn to route by size if it matters."""
        nums, target = problem
        n = len(nums)
        return [
            abs(target) / 63.0,           # |target| up to hi*max_n
            sum(nums) / 63.0,
            max(nums) / 9.0,
            (n - 3) / 4.0,                # n in {3,5,7} -> {0, 0.5, 1.0}
        ]

    def _argmax_random_tiebreak(self, scores):
        """Argmax that breaks ties uniformly at random — matters before SGD
        differentiates the scoring heads."""
        m = max(scores.values())
        cands = [sid for sid, s in scores.items() if abs(s - m) < 1e-9]
        return cands[0] if len(cands) == 1 else self.rng.choice(cands)

    def pick(self, problem):
        f = self.features(problem)
        if self.rng.random() < self.epsilon():
            choice = self.rng.choice(self.ids)
            return choice, f, "explore"
        scores = {sid: self.scorers[sid].forward(f)[0] for sid in self.ids}
        return self._argmax_random_tiebreak(scores), f, "exploit"

    def update(self, chosen_id, features, reward):
        self.scorers[chosen_id].fit([(features, float(reward))],
                                    epochs=1, lr=self.lr, r=self.rng)
        self.pull_counts[chosen_id] += 1
        self.t += 1

    def scores(self, problem):
        f = self.features(problem)
        return {sid: self.scorers[sid].forward(f)[0] for sid in self.ids}

    def greedy_pick(self, problem):
        """Pure-exploit pick (no ε) — used by the governor for canary evaluation."""
        return self._argmax_random_tiebreak(self.scores(problem))

    def snapshot(self):
        """Capture all scorers' weights for rollback by a RouterGovernor."""
        return {sid: self.scorers[sid].snapshot() for sid in self.ids}

    def restore(self, snap):
        for sid, s in snap.items():
            self.scorers[sid].restore(s)
