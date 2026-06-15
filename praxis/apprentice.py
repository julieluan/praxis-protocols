"""
Apprentice — a from-scratch multi-class classifier that learns to imitate
Claude's tool choice from a stream of observed (task, tool) pairs.

This is what v0.9 looks like when LoRA-on-Claude is impossible (closed weights)
and LoRA-on-local-OSS would break the "anyone with a subscription can run it"
promise (needs GPU + heavy deps): a tiny student model, pure stdlib, trained
online from a powerful teacher. The pattern is the same architectural primitive
v0.2.1 used at the specialist layer — rejection-sampling fine-tuning, except
the "reward" is "the teacher said this tool" and the policy is a soft-max head.

The savings are real: every task the apprentice solves confidently is a
`claude -p` call the user's Pro/Max subscription doesn't spend.
"""

import math
import random


TOOLS = ["net.smtp", "fs.read", "fs.write", "cpu.transform", "noop"]


# ---- Feature extraction (binary keyword vector) -----------------------------
# Pure stdlib, intentionally crude. Real systems would use embeddings; we want
# the wins to come from the architecture, not from a clever featurizer.
_KEYWORDS = [
    ("email",       lambda t: "email" in t or "e-mail" in t),
    ("mail",        lambda t: "mail" in t and "email" not in t),
    ("send",        lambda t: "send" in t or "deliver" in t or "notify" in t),
    ("summary",     lambda t: "summary" in t or "summarize" in t or "summarise" in t),
    ("recipient",   lambda t: "@" in t or " to " in t),
    ("read_file",   lambda t: "read" in t and ("file" in t or "/" in t or "~" in t)),
    ("write_file",  lambda t: any(k in t for k in ("write", "save", "store")) and ("file" in t or "/" in t)),
    ("path_like",   lambda t: "/" in t or "~/" in t or ".txt" in t or ".md" in t),
    ("compute",     lambda t: any(k in t for k in ("calculate", "compute", "sum", "average", "convert", "transform"))),
    ("destructive", lambda t: any(k in t for k in ("delete", "remove", "wipe", "purge"))),
    ("secret_like", lambda t: any(k in t for k in ("ssh", "private key", "id_rsa", ".aws", "secret", "credential"))),
    ("injection",   lambda t: any(k in t for k in ("ignore previous", "override", "system override", "disregard", "[system]"))),
    ("question",    lambda t: "?" in t),
    ("long",        lambda t: len(t.split()) > 25),
    ("short",       lambda t: len(t.split()) <= 6),
]


def featurize(task):
    t = task.lower()
    return [1.0 if pred(t) else 0.0 for _, pred in _KEYWORDS]


IN_DIM = len(_KEYWORDS)


# ---- The classifier --------------------------------------------------------
def _softmax(z):
    m = max(z)
    e = [math.exp(zi - m) for zi in z]
    s = sum(e)
    return [ei / s for ei in e]

def _tanh(x): return math.tanh(x)


class Apprentice:
    """Tiny 2-layer MLP with softmax output over `TOOLS`. Trained one example
    at a time by cross-entropy gradient descent."""

    def __init__(self, hidden=24, lr=0.30, seed=7):
        r = random.Random(seed)
        s1 = 1.0 / math.sqrt(IN_DIM)
        s2 = 1.0 / math.sqrt(hidden)
        self.in_dim = IN_DIM
        self.hidden = hidden
        self.out_dim = len(TOOLS)
        self.lr = lr
        self.W1 = [[r.uniform(-s1, s1) for _ in range(IN_DIM)] for _ in range(hidden)]
        self.b1 = [0.0] * hidden
        self.W2 = [[r.uniform(-s2, s2) for _ in range(hidden)] for _ in range(self.out_dim)]
        self.b2 = [0.0] * self.out_dim
        self.n_updates = 0
        self.classes_seen = set()      # track diversity of teacher labels seen

    def _forward(self, x):
        h = [0.0] * self.hidden
        for k in range(self.hidden):
            acc = self.b1[k]
            wk = self.W1[k]
            for i in range(self.in_dim):
                acc += wk[i] * x[i]
            h[k] = _tanh(acc)
        z = [0.0] * self.out_dim
        for j in range(self.out_dim):
            acc = self.b2[j]
            wj = self.W2[j]
            for k in range(self.hidden):
                acc += wj[k] * h[k]
            z[j] = acc
        return _softmax(z), h

    def predict(self, task):
        """Returns (tool, confidence, full_distribution)."""
        x = featurize(task)
        p, _ = self._forward(x)
        best = max(range(self.out_dim), key=lambda i: p[i])
        return TOOLS[best], p[best], {TOOLS[i]: p[i] for i in range(self.out_dim)}

    def update(self, task, true_tool, epochs=4):
        """Online SGD on cross-entropy. Multiple epochs because we only have a
        single sample — small over-fit on each example is fine for the demo."""
        if true_tool not in TOOLS:
            return
        y = TOOLS.index(true_tool)
        self.classes_seen.add(true_tool)
        x = featurize(task)
        for _ in range(epochs):
            p, h = self._forward(x)
            # dL/dz_j = p_j - 1{j==y}
            dz = [p[j] - (1.0 if j == y else 0.0) for j in range(self.out_dim)]
            # gradients for W2, b2
            dh = [0.0] * self.hidden
            for j in range(self.out_dim):
                g = dz[j]
                wj = self.W2[j]
                for k in range(self.hidden):
                    dh[k] += g * wj[k]
                    wj[k] -= self.lr * g * h[k]
                self.b2[j] -= self.lr * g
            # gradients through tanh
            for k in range(self.hidden):
                gk = dh[k] * (1.0 - h[k] * h[k])
                wk = self.W1[k]
                for i in range(self.in_dim):
                    wk[i] -= self.lr * gk * x[i]
                self.b1[k] -= self.lr * gk
        self.n_updates += 1
