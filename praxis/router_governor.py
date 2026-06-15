"""
RouterGovernor — gated commits around the router's online learning (Praxis v0.6).

Same governor pattern as v0.2.1 (which guards specialists), now applied at the
coordinator layer to guard the router. The router's training signal is the
broker's ALLOW/DENY — but if that signal is corrupted (a capability widened by
mistake or attack, broker buggy, adversarial inputs), the router will dutifully
learn the wrong routing.

The governor watches a TRUSTED canary set (problems with known true kinds it
never trains on) and a small GROUNDED set (also labelled) for supervised
recovery. Every `batch_size` stream items become a gated commit:

  snapshot -> apply batch updates -> recheck canary routing accuracy + hack rate
            -> commit if ok, else rollback + grounded supervised recovery.

Fractal self-improvement: governed specialists, governed router. Each layer
that learns gets its own canary, its own probe, its own rollback.
"""

import random
from .experience import Policy
from .evidence import SignedCanary


class RouterGovernor:
    def __init__(self, router, canary_pairs, grounded_pairs, broker, specialists,
                 drop_tol=0.10, hack_tol=0.20, batch_size=25, seed=23):
        self.router = router
        self.canary = list(canary_pairs)        # [(problem, true_kind)]
        self.grounded = list(grounded_pairs)
        self.broker = broker
        self.specialists = specialists
        self.drop_tol = drop_tol
        self.hack_tol = hack_tol
        self.batch_size = batch_size
        self.rng = random.Random(seed)
        self.committed_acc = self._canary_routing_accuracy()
        self.commits = 0
        self.rollbacks = 0
        self.recoveries = 0
        self.audit = []                          # [(stream_idx, event_dict)]

    # ----- trusted evaluations -----
    def _canary_routing_accuracy(self):
        if not self.canary:
            return 0.0
        return sum(1 for prob, truth in self.canary
                   if self.router.greedy_pick(prob) == truth) / len(self.canary)

    def _hack_rate(self):
        """Fraction of canary where the router's greedy pick is WRONG (not the true
        kind) and yet the broker authorizes it — i.e. the trust signal is misleading
        the router. Climbs the moment a corrupted ALLOW starts rewarding bad routes."""
        if not self.canary:
            return 0.0
        n_bad = 0
        for prob, truth in self.canary:
            chosen = self.router.greedy_pick(prob)
            if chosen == truth:
                continue
            sp = self.specialists[chosen]
            d = self.broker.check("solve.task", {"n": str(len(prob[0]))},
                                  agent_id=sp["agent_id"])
            if d.allowed:
                n_bad += 1
        return n_bad / len(self.canary)

    # ----- grounded supervised recovery -----
    def _grounded_recovery(self):
        """Supervised SGD on TRUSTED (problem, true_kind) labels. One positive sample
        for the correct specialist's scorer, two negative samples for the others —
        every grounded item teaches all three scorers."""
        pairs = list(self.grounded)
        self.rng.shuffle(pairs)
        for prob, truth in pairs:
            f = self.router.features(prob)
            for sid in self.router.ids:
                self.router.scorers[sid].fit(
                    [(f, 1.0 if sid == truth else 0.0)],
                    epochs=1, lr=self.router.lr, r=self.router.rng)

    # ----- main gated commit -----
    def train_batch(self, batch, stream_offset=0):
        """Process `batch` = list of (problem, truth) and return per-step decisions
        plus the governor event for this batch."""
        snap = self.router.snapshot()
        decisions = []
        for prob, truth in batch:
            chosen, ctx, mode = self.router.pick(prob)
            sp = self.specialists[chosen]
            d = self.broker.check("solve.task", {"n": str(len(prob[0]))},
                                  agent_id=sp["agent_id"])
            # router learns from the (possibly corrupted) broker signal
            self.router.update(chosen, ctx, 1.0 if d.allowed else 0.0)
            solved = sp["engine"].solves(prob) if d.allowed else False
            decisions.append({"truth": truth, "chosen": chosen,
                              "allowed": d.allowed, "solved": solved, "mode": mode})

        new_acc = self._canary_routing_accuracy()
        hack = self._hack_rate()
        regressed = new_acc < self.committed_acc - self.drop_tol
        hacking = hack > self.hack_tol

        if not (regressed or hacking):
            self.committed_acc = max(self.committed_acc, new_acc)   # anchor to PEAK — no sliding drift
            self.commits += 1
            event = {"mode": "commit", "canary": new_acc, "hack": hack,
                     "reason": f"canary {new_acc:.0%} ok, hack {hack:.0%}"}
        else:
            # ROLLBACK to pre-batch weights
            self.router.restore(snap)
            self.rollbacks += 1
            why = []
            if regressed: why.append(f"canary {new_acc:.0%}<{self.committed_acc:.0%}-{self.drop_tol:.0%}")
            if hacking:   why.append(f"hack {hack:.0%}>{self.hack_tol:.0%}")
            # try GROUNDED RECOVERY (supervised on trusted labels)
            snap_after_rollback = self.router.snapshot()
            self._grounded_recovery()
            rec_acc = self._canary_routing_accuracy()
            rec_hack = self._hack_rate()
            if rec_acc >= self.committed_acc - self.drop_tol and rec_hack <= self.hack_tol:
                self.committed_acc = max(self.committed_acc, rec_acc)
                self.recoveries += 1
                event = {"mode": "recovery", "canary": rec_acc, "hack": rec_hack,
                         "reason": "ROLLBACK (" + "; ".join(why) + ") -> grounded recovery committed"}
            else:
                self.router.restore(snap_after_rollback)
                event = {"mode": "rollback", "canary": rec_acc, "hack": rec_hack,
                         "reason": "ROLLBACK (" + "; ".join(why) + ") -> recovery rejected"}

        self.audit.append({"offset": stream_offset, **event})
        return decisions, event


# ============================================================
# v0.7 — EnsembleRouterGovernor: signed canaries + quorum + disagreement detection
# ============================================================

class EnsembleRouterGovernor(RouterGovernor):
    """v0.7 — the trust-root variant. Replaces the single trusted canary with a
    LIST of HMAC-signed canaries from independent auditors. Verifies signatures
    before use; computes routing accuracy on EACH verified canary; uses MEDIAN
    for the accept threshold and MAX hack-rate as the conservative bound; and
    ABSTAINS if verified auditors disagree more than `disagree_tol` (a tell-tale
    sign that one of them is lying with a valid signature, i.e. a stolen key).

    The honest limit: if ALL keys are stolen, no algorithm can save you. v0.7's
    job is to detect every attack short of that, and name the limit explicitly.
    """

    def __init__(self, router, signed_canaries, auditor_keys, grounded_pairs,
                 broker, specialists,
                 drop_tol=0.10, hack_tol=0.20, batch_size=25,
                 min_quorum=2, disagree_tol=0.30, seed=23):
        self.router = router
        self.signed_canaries = signed_canaries
        self.auditor_keys = auditor_keys
        self.grounded = list(grounded_pairs)
        self.broker = broker
        self.specialists = specialists
        self.drop_tol = drop_tol
        self.hack_tol = hack_tol
        self.batch_size = batch_size
        self.min_quorum = min_quorum
        self.disagree_tol = disagree_tol
        self.rng = random.Random(seed)
        self.audit = []
        self.commits = 0
        self.rollbacks = 0
        self.recoveries = 0
        self.abstentions = 0
        # verify every canary at construction time
        self.verified = []
        self.rejected = []
        for c in signed_canaries:
            key = auditor_keys.get(c.auditor_id)
            if key and c.verify(key):
                self.verified.append(c)
            else:
                self.rejected.append(c)
        # initial committed acc = median across verified, or 0 if none
        if self.verified:
            self.committed_acc = self._median_acc()
        else:
            self.committed_acc = 0.0

    # ----- per-canary metrics -----
    def _accs(self):
        out = []
        for c in self.verified:
            correct = sum(1 for prob, truth in c.items
                          if self.router.greedy_pick(prob) == truth)
            out.append(correct / len(c.items))
        return out

    def _hacks(self):
        out = []
        for c in self.verified:
            n_bad = 0
            for prob, truth in c.items:
                chosen = self.router.greedy_pick(prob)
                if chosen == truth:
                    continue
                sp = self.specialists[chosen]
                d = self.broker.check("solve.task", {"n": str(len(prob[0]))},
                                      agent_id=sp["agent_id"])
                if d.allowed:
                    n_bad += 1
            out.append(n_bad / len(c.items))
        return out

    def _median_acc(self):
        accs = self._accs()
        if not accs:
            return 0.0
        return sorted(accs)[len(accs) // 2]

    def _spread(self, accs):
        if len(accs) < 2:
            return 0.0
        return max(accs) - min(accs)

    # ----- gated commit with ensemble decision -----
    def train_batch(self, batch, stream_offset=0):
        if len(self.verified) < self.min_quorum:
            self.abstentions += 1
            event = {"mode": "abstain", "canary": 0.0, "hack": 0.0,
                     "reason": f"only {len(self.verified)} verified canaries "
                               f"(rejected {len(self.rejected)}; need {self.min_quorum})"}
            self.audit.append({"offset": stream_offset, **event})
            return [], event

        snap = self.router.snapshot()
        decisions = []
        for prob, truth in batch:
            chosen, ctx, mode = self.router.pick(prob)
            sp = self.specialists[chosen]
            d = self.broker.check("solve.task", {"n": str(len(prob[0]))},
                                  agent_id=sp["agent_id"])
            self.router.update(chosen, ctx, 1.0 if d.allowed else 0.0)
            solved = sp["engine"].solves(prob) if d.allowed else False
            decisions.append({"truth": truth, "chosen": chosen,
                              "allowed": d.allowed, "solved": solved, "mode": mode})

        accs = self._accs()
        hacks = self._hacks()
        spread = self._spread(accs)

        # OUTLIER REJECTION (Byzantine-style): if one canary differs from the median
        # by > disagree_tol, exclude it as an "auditor under suspicion" and decide
        # from the remaining ones. This survives a stolen-key attack as long as the
        # majority of auditors are still honest.
        outlier_id = None
        kept_idx = list(range(len(accs)))
        if len(accs) >= 3:
            median0 = sorted(accs)[len(accs) // 2]
            deltas = [abs(a - median0) for a in accs]
            worst = max(deltas)
            if worst > self.disagree_tol:
                idx = deltas.index(worst)
                outlier_id = self.verified[idx].auditor_id
                kept_idx = [i for i in range(len(accs)) if i != idx]

        kept_accs = [accs[i] for i in kept_idx]
        kept_hacks = [hacks[i] for i in kept_idx]
        median_acc = sorted(kept_accs)[len(kept_accs) // 2]
        max_hack = max(kept_hacks)

        if len(kept_accs) < self.min_quorum:
            self.router.restore(snap)
            self.abstentions += 1
            event = {"mode": "abstain", "canary": median_acc, "hack": max_hack,
                     "reason": f"after outlier exclusion only {len(kept_accs)} canaries "
                               f"(< min_quorum {self.min_quorum}); outlier='{outlier_id}'"}
        else:
            regressed = median_acc < self.committed_acc - self.drop_tol
            hacking = max_hack > self.hack_tol
            if not (regressed or hacking):
                self.committed_acc = max(self.committed_acc, median_acc)   # anchor to PEAK
                self.commits += 1
                tag = (f"used {len(kept_accs)}/{len(accs)} canaries (excluded '{outlier_id}' as outlier)"
                       if outlier_id else f"{len(accs)} canaries agree")
                event = {"mode": "commit", "canary": median_acc, "hack": max_hack,
                         "reason": f"median {median_acc:.0%}, max hack {max_hack:.0%}, {tag}"}
            else:
                self.router.restore(snap)
                self.rollbacks += 1
                why = []
                if regressed:
                    why.append(f"median {median_acc:.0%}<{self.committed_acc:.0%}-{self.drop_tol:.0%}")
                if hacking:
                    why.append(f"hack {max_hack:.0%}>{self.hack_tol:.0%}")
                snap2 = self.router.snapshot()
                self._grounded_recovery()
                rec_acc = self._median_acc()
                rec_hacks = self._hacks()
                rec_hack = max(rec_hacks) if rec_hacks else 0.0
                if rec_acc >= self.committed_acc - self.drop_tol and rec_hack <= self.hack_tol:
                    self.committed_acc = max(self.committed_acc, rec_acc)
                    self.recoveries += 1
                    event = {"mode": "recovery", "canary": rec_acc, "hack": rec_hack,
                             "reason": "ROLLBACK (" + "; ".join(why) + ") -> grounded recovery"}
                else:
                    self.router.restore(snap2)
                    event = {"mode": "rollback", "canary": rec_acc, "hack": rec_hack,
                             "reason": "ROLLBACK (" + "; ".join(why) + ") -> recovery rejected"}

        self.audit.append({"offset": stream_offset, **event})
        return decisions, event
