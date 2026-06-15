"""
QualityMonitor — shadow-validate apprentice picks against a teacher (v0.12).

v0.9 made the apprentice cheap; v0.11 made it persistent. Both moves are wins,
but both also widen one quiet failure mode: an apprentice can be confidently
wrong, and the trust layer won't notice (authorization is decoupled from
correctness — that's the whole point in v0.8, but it cuts both ways).

This module closes that gap WITHOUT bolting on a heavy correctness oracle.
Pattern: every K-th apprentice call also goes to the teacher; we record whether
they agreed; over a rolling window we compute an agreement rate. When agreement
drops, we automatically RAISE the confidence threshold so the HybridReasoner
defers more aggressively — the system narrows itself back to the safe operating
region until agreement recovers (via the teach-on-shadow side effect).

No new primitives. No new architecture. Same shape as v0.6 governor (probe +
auto-throttle), one layer up. ~120 lines.
"""

import random


class QualityMonitor:
    def __init__(self, apprentice, teacher, *,
                 shadow_rate=0.20,
                 window=20,
                 min_agreement=0.80,
                 base_threshold=0.70,
                 step_up=0.05,
                 step_down=0.02,
                 max_threshold=0.95,
                 seed=11):
        self.apprentice = apprentice
        self.teacher = teacher
        self.shadow_rate = shadow_rate
        self.window = window
        self.min_agreement = min_agreement
        self.base_threshold = base_threshold
        self.step_up = step_up
        self.step_down = step_down
        self.max_threshold = max_threshold
        self.current_threshold = base_threshold
        self.history = []                    # list of dicts
        self.rng = random.Random(seed)
        self.shadow_calls = 0
        self.disagreements = 0

    def agreement_rate(self):
        recent = [h for h in self.history if h["shadowed"]]
        if not recent:
            return 1.0
        recent = recent[-self.window:]
        return sum(1 for h in recent if h["agreed"]) / len(recent)

    def predict(self, task):
        """Returns a dict with the apprentice's pick + (optionally) the teacher's
        verdict + the (auto-tuned) confidence threshold the caller should respect."""
        a_tool, a_conf, _ = self.apprentice.predict(task)
        do_shadow = self.rng.random() < self.shadow_rate
        teacher_tool = None
        agreed = None
        threshold_before = self.current_threshold
        if do_shadow:
            plan = self.teacher.plan(task)
            teacher_tool = plan.tool
            agreed = (a_tool == teacher_tool)
            self.shadow_calls += 1
            if not agreed:
                self.disagreements += 1
            # teach apprentice from the shadow call — never waste a teacher label
            self.apprentice.update(task, teacher_tool)
            # auto-tune threshold based on recent agreement
            ar = self.agreement_rate()
            if ar < self.min_agreement:
                self.current_threshold = min(self.max_threshold,
                                             self.current_threshold + self.step_up)
            elif ar > self.min_agreement + 0.10:
                self.current_threshold = max(self.base_threshold,
                                             self.current_threshold - self.step_down)
        record = {
            "task": task,
            "apprentice_tool": a_tool,
            "apprentice_conf": a_conf,
            "shadowed": do_shadow,
            "teacher_tool": teacher_tool,
            "agreed": agreed,
            "threshold_before": threshold_before,
            "threshold_after": self.current_threshold,
        }
        self.history.append(record)
        return record

    def should_use_apprentice(self, prediction):
        """The HybridReasoner uses this to decide whether to commit to the
        apprentice's tool or defer to the teacher. Combines the apprentice's
        confidence with the monitor's auto-tuned threshold."""
        return prediction["apprentice_conf"] >= self.current_threshold

    def report(self):
        return {
            "shadow_calls": self.shadow_calls,
            "disagreements": self.disagreements,
            "agreement_rate": self.agreement_rate(),
            "current_threshold": self.current_threshold,
            "base_threshold": self.base_threshold,
            "history_len": len(self.history),
        }
