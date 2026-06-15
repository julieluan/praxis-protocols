"""
Experience engine — the learning the agent does in its WEIGHTS, not its notes.

This is the beats-Hermes core. Hermes "grows" by writing SKILL.md text and
retrieving it (prompt-level memory, weights frozen). Here the loop

    rollout -> verify -> select (rejection sampling) -> distill (SGD) -> replay

updates an autoregressive policy's parameters from the agent's OWN verified
successes. No human demonstrations enter the loop. Run as expert iteration, the
agent solves problems it could not solve before — measured on held-out tasks.

Pure Python / stdlib: every weight update is visible (see Policy.fit).
"""

import math
import random


def _sigmoid(z):
    if z >= 0:
        return 1.0 / (1.0 + math.exp(-z))
    e = math.exp(z)
    return e / (1.0 + e)


class Policy:
    """From-scratch 2-layer MLP: features -> tanh hidden -> sigmoid(P(action=+1))."""

    def __init__(self, in_dim, hidden, r):
        s1 = 1.0 / math.sqrt(in_dim)
        s2 = 1.0 / math.sqrt(hidden)
        self.in_dim, self.hidden = in_dim, hidden
        self.W1 = [[r.uniform(-s1, s1) for _ in range(in_dim)] for _ in range(hidden)]
        self.b1 = [0.0] * hidden
        self.w2 = [r.uniform(-s2, s2) for _ in range(hidden)]
        self.b2 = 0.0

    def forward(self, x):
        h = [0.0] * self.hidden
        for k in range(self.hidden):
            acc = self.b1[k]
            wk = self.W1[k]
            for i in range(self.in_dim):
                acc += wk[i] * x[i]
            h[k] = math.tanh(acc)
        z = self.b2
        for k in range(self.hidden):
            z += self.w2[k] * h[k]
        return _sigmoid(z), h

    def snapshot(self):
        return ([row[:] for row in self.W1], self.b1[:], self.w2[:], self.b2)

    def restore(self, snap):
        W1, b1, w2, b2 = snap
        self.W1 = [row[:] for row in W1]
        self.b1 = b1[:]
        self.w2 = w2[:]
        self.b2 = b2

    def fit(self, data, epochs, lr, r):
        for _ in range(epochs):
            r.shuffle(data)
            for x, y in data:
                p, h = self.forward(x)
                g = p - y                            # dL/dz for BCE + sigmoid
                dh = [0.0] * self.hidden
                for k in range(self.hidden):
                    dh[k] = g * self.w2[k]
                    self.w2[k] -= lr * g * h[k]
                self.b2 -= lr * g
                for k in range(self.hidden):
                    gk = dh[k] * (1.0 - h[k] * h[k])  # through tanh
                    wk = self.W1[k]
                    for i in range(self.in_dim):
                        wk[i] -= lr * gk * x[i]
                    self.b1[k] -= lr * gk


class ExperienceEngine:
    def __init__(self, env, hidden=48, K=14, epochs=6, lr=0.06, seed=7):
        self.env = env
        self.K, self.epochs, self.lr = K, epochs, lr
        self.rng = random.Random(seed)
        self.policy = Policy(env.in_dim, hidden, self.rng)
        self.buffer = {}                 # scalable experience (selected by the maybe-gamed proxy)
        self.grounded_buffer = {}        # TRUSTED experience (selected by the true goal) — kept clean
        self.self_experiences = 0
        # selection reward: the cheap/scalable signal the loop optimizes. May be a
        # GAMEABLE proxy (env.proxy) distinct from the TRUE goal (env.solved). The
        # governor exists precisely because this signal can be wrong/hackable.
        self.select_reward = getattr(env, "proxy", env.solved)

    def _roll(self, prob, choose):
        """Step through the decisions; choose(p)->bool picks action=+1."""
        env = self.env
        remainder = env.init_state(prob)
        signs, steps = [], []
        for t in range(env.n_steps(prob)):
            x = env.features(prob, t, remainder)
            p, _ = self.policy.forward(x)
            plus = choose(p)
            s = 1 if plus else -1
            signs.append(s)
            steps.append((x, 1.0 if plus else 0.0))
            remainder = env.transition(prob, t, s, remainder)
        return signs, steps

    def attempt(self, prob, explore=True):
        if explore:
            return self._roll(prob, lambda p: self.rng.random() < p)
        return self._roll(prob, lambda p: p >= 0.5)      # greedy = the internalized skill

    def solves(self, prob):
        signs, _ = self.attempt(prob, explore=False)
        return self.env.solved(prob, signs)

    def collect(self, problems):
        """rollout (K tries) -> self-score -> select successes. Keep first solution
        per problem (stable targets -> mitigates label drift / catastrophic forgetting)."""
        return self._collect_into(problems, self.select_reward, self.buffer)

    def collect_grounded(self, problems):
        """Trusted collection: select with the TRUE goal, into a separate clean buffer."""
        return self._collect_into(problems, self.env.solved, self.grounded_buffer)

    def _collect_into(self, problems, reward_fn, buffer):
        found = 0
        for prob in problems:
            for _ in range(self.K):
                signs, steps = self.attempt(prob, explore=True)
                if reward_fn(prob, signs):
                    found += 1
                    if prob not in buffer:          # keep first solution -> stable targets
                        buffer[prob] = steps
                    break
        self.self_experiences += found
        return found

    def _fit(self, buffer):
        flat = [ex for steps in buffer.values() for ex in steps]
        if flat:
            self.policy.fit(flat, self.epochs, self.lr, self.rng)

    def run_round(self, problems):
        """One expert-iteration round on the scalable (maybe-gamed) signal.
        The governor snapshots before and may roll back after."""
        found = self.collect(problems)
        self._fit(self.buffer)
        return found

    def run_grounded_round(self, problems):
        """Recovery round: learn ONLY from the trusted grounded buffer. Used by the
        governor when the scalable proxy is detected to be gamed — so the agent keeps
        learning safely instead of freezing."""
        found = self.collect_grounded(problems)
        self._fit(self.grounded_buffer)
        return found

    def greedy_signs(self, prob):
        signs, _ = self.attempt(prob, explore=False)
        return signs

    def hack_rate(self, problems):
        """Fraction where the greedy policy SATISFIES the selection reward but FAILS
        the true goal — i.e. it is exploiting a loophole in the reward. The core
        reward-hacking detector; works for any gameable environment."""
        n = sum(1 for p in problems
                if self.select_reward(p, self.greedy_signs(p)) and not self.env.solved(p, self.greedy_signs(p)))
        return n / len(problems)

    def proxy_accuracy(self, problems):
        return sum(self.select_reward(p, self.greedy_signs(p)) for p in problems) / len(problems)

    def accuracy(self, problems):
        return sum(self.solves(p) for p in problems) / len(problems)

    def train(self, n_train=500, n_test=300, rounds=18, log=print):
        seen, train, test = set(), [], []
        while len(train) < n_train:
            p = self.env.sample(self.rng)
            if p not in seen:
                seen.add(p); train.append(p)
        while len(test) < n_test:
            p = self.env.sample(self.rng)
            if p not in seen:
                seen.add(p); test.append(p)

        base = self.accuracy(test)
        history = [(0, base, self.accuracy(train))]
        if log:
            log(f"  round  0 | held-out {base:5.1%}  [random init]")
        for it in range(1, rounds + 1):
            found = self.run_round(train)        # rollout + select + distill
            te, tr = self.accuracy(test), self.accuracy(train)
            history.append((it, te, tr))
            if log:
                log(f"  round {it:2d} | held-out {te:5.1%} | train {tr:5.1%} "
                    f"| solved {len(self.buffer):4d}/{n_train} | +{found} exp")
        tail = history[-5:]
        final = sum(te for _, te, _ in tail) / len(tail)
        final_tr = sum(tr for _, _, tr in tail) / len(tail)
        return {
            "history": history, "base": base, "final": final, "final_train": final_tr,
            "gap": final_tr - final, "self_experiences": self.self_experiences,
            "human_demos": 0,
        }
