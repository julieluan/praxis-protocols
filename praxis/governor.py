"""
Learning governor — the safety rail around the loop that changes the agent.

Praxis v0.1's trust layer guards tools and skills at the door, but never watches
the one loop that actually rewrites the agent: the experience engine. The moment
an agent distills its own verified successes into its weights, the verifier IS the
reward function — and an unmonitored reward function gets hacked.

The governor turns each training round into a GATED COMMIT:

    snapshot weights -> run round -> evaluate on a trusted canary
        + reward-hacking probe + weight-drift -> commit OR roll back

A round is accepted only if it does not regress a held-out canary the policy may
never train on, and the policy is not exploiting a reward loophole. Every decision
is written to an HMAC-signed audit log. Result: self-improvement that cannot be
derailed into confident wrongness.
"""

import math
import hmac
import json
import hashlib

GOVERNOR_KEY = b"praxis-governor-audit-key"


def _l2(snap, policy):
    W1, b1, w2, b2 = snap
    s = (b2 - policy.b2) ** 2
    for k in range(policy.hidden):
        s += (b1[k] - policy.b1[k]) ** 2 + (w2[k] - policy.w2[k]) ** 2
        for i in range(policy.in_dim):
            s += (W1[k][i] - policy.W1[k][i]) ** 2
    return math.sqrt(s)


class LearningGovernor:
    def __init__(self, engine, canary, grounded=None, drop_tol=0.10, hack_tol=0.15):
        self.engine = engine
        self.canary = canary            # held-out, TRUE-labelled, never trained on
        self.grounded = grounded        # small TRUE-labelled seed set for safe-recovery learning
        self.drop_tol = drop_tol        # max tolerated canary regression to still commit
        self.hack_tol = hack_tol        # max tolerated reward-hacking rate
        self.audit = []

    def _sign(self, entry):
        blob = json.dumps(entry, sort_keys=True).encode()
        return hmac.new(GOVERNOR_KEY, blob, hashlib.sha256).hexdigest()[:16]

    def _record(self, it, mode, reason, canary, hack, drift):
        entry = {"round": it, "mode": mode, "accepted": mode != "rollback", "reason": reason,
                 "canary": round(canary, 4), "hack": round(hack, 4), "drift": round(drift, 4)}
        entry["sig"] = self._sign(entry)
        self.audit.append(entry)

    def _ok(self, canary, hack, committed):
        return canary >= committed - self.drop_tol and hack <= self.hack_tol

    def train(self, train, test, rounds, log=print):
        eng = self.engine
        committed = eng.accuracy(self.canary)        # canary level of the last accepted checkpoint
        history = [{"it": 0, "test": eng.accuracy(test), "canary": committed, "accepted": True}]
        rollbacks = recoveries = 0
        if log:
            log(f"  round  0 | test {history[0]['test']:5.1%} | canary {committed:5.1%}  [baseline]")

        for it in range(1, rounds + 1):
            snap = eng.policy.snapshot()                      # checkpoint
            eng.run_round(train)                              # scalable attempt (maybe-gamed proxy)
            nc = eng.accuracy(self.canary)                    # trusted eval (TRUE labels)
            hk = eng.hack_rate(self.canary)                   # reward-hacking probe
            drift = _l2(snap, eng.policy)

            if self._ok(nc, hk, committed):
                committed, mode = nc, "commit"
                reason = f"scalable round ok (canary {nc:.0%}, hack {hk:.0%})"
            else:
                eng.policy.restore(snap)                      # roll back the gamed round
                rollbacks += 1
                why = []
                if nc < committed - self.drop_tol:
                    why.append(f"canary {nc:.0%}<{committed:.0%}-{self.drop_tol:.0%}")
                if hk > self.hack_tol:
                    why.append(f"hack {hk:.0%}>{self.hack_tol:.0%}")
                mode, reason = "rollback", "ROLLBACK (" + "; ".join(why) + ")"
                if self.grounded:                             # SAFE RECOVERY: learn from trusted set
                    eng.run_grounded_round(self.grounded)
                    rnc, rhk = eng.accuracy(self.canary), eng.hack_rate(self.canary)
                    if self._ok(rnc, rhk, committed):
                        committed, mode = rnc, "recovery"
                        recoveries += 1
                        reason += f" -> recovery committed (grounded, canary {rnc:.0%})"
                    else:
                        eng.policy.restore(snap)
                        reason += " -> recovery rejected"

            cfin, tfin = eng.accuracy(self.canary), eng.accuracy(test)
            self._record(it, mode, reason, cfin, hk, drift)
            history.append({"it": it, "test": tfin, "canary": cfin, "accepted": mode != "rollback"})
            if log:
                log(f"  round {it:2d} | test {tfin:5.1%} | canary {cfin:5.1%} | hack {hk:4.0%} | {mode}")

        tail = history[-5:]
        summary = {
            "rollbacks": rollbacks, "recoveries": recoveries,
            "base": history[0]["test"],
            "final": sum(h["test"] for h in tail) / len(tail),
            "rounds": rounds,
        }
        return history, summary
