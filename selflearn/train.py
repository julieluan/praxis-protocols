#!/usr/bin/env python3
"""
Self-improving reasoning agent — experience-driven continual learning PoC.

Pure Python (stdlib only). No numpy, no torch. Every weight update is visible.
Maps 1:1 to the 8 steps in ../experience-learning.html  §3.

The agent NEVER sees a human-provided solution. It only learns from its own
attempts that the verifier judged correct ("Era of Experience"): the
use -> score -> select -> retrain loop, run as expert iteration on held-out data.

The policy is AUTOREGRESSIVE: it decides one sign at a time, conditioned on the
running remainder — i.e. it reasons step by step, so it can represent the joint
constraint that a mean-field (independent-per-position) policy cannot.
"""

import random
import math
import os

# ----------------------------- config -----------------------------
SEED      = 7
N_NUMS    = 5          # numbers per problem
LO, HI    = 1, 9
N_TRAIN   = 700
N_TEST    = 300
HIDDEN    = 48
ROUNDS    = 28
K         = 14         # rollouts sampled per problem per round
EPOCHS    = 6          # passes over the replay buffer each round
LR        = 0.06
HERE      = os.path.dirname(os.path.abspath(__file__))

rng = random.Random(SEED)
SCALE = HI * N_NUMS    # normalization scale for sums / remainders


# ============================================================
# STEP 1 — task environment + verifiable reward
#   Given N numbers and a target, pick a +/- sign for each number so the signed
#   sum hits the target. Reward is program-checkable (no human labels). Every
#   problem is solvable by construction.
# ============================================================
def make_problem(r):
    numbers = [r.randint(LO, HI) for _ in range(N_NUMS)]
    true_signs = [r.choice((-1, 1)) for _ in range(N_NUMS)]
    target = sum(s * n for s, n in zip(true_signs, numbers))
    return (tuple(numbers), target)

def reward(prob, signs):
    numbers, target = prob
    return 1 if sum(s * n for s, n in zip(signs, numbers)) == target else 0

def step_features(numbers, t, remainder):
    """State for deciding the sign of numbers[t]: the number itself, how far we
    still are from the target (remainder), how much swing the remaining numbers
    can still provide, and how many decisions are left."""
    rem_after = sum(numbers[t + 1:])
    return [numbers[t] / HI, remainder / SCALE, rem_after / SCALE,
            (N_NUMS - t) / N_NUMS]

IN_DIM = 4


# ============================================================
# STEP 2 — policy model: a from-scratch 2-layer MLP with backprop.
#   forward:  x -> tanh(W1 x + b1) -> sigmoid(w2 . h + b2) = P(sign = +1)
#   One scalar output (this step's sign). These weights are what the loop trains.
# ============================================================
def _sigmoid(z):
    if z >= 0:
        return 1.0 / (1.0 + math.exp(-z))
    e = math.exp(z)
    return e / (1.0 + e)

class Policy:
    def __init__(self, r):
        s1 = 1.0 / math.sqrt(IN_DIM)
        s2 = 1.0 / math.sqrt(HIDDEN)
        self.W1 = [[r.uniform(-s1, s1) for _ in range(IN_DIM)] for _ in range(HIDDEN)]
        self.b1 = [0.0] * HIDDEN
        self.w2 = [r.uniform(-s2, s2) for _ in range(HIDDEN)]
        self.b2 = 0.0

    def forward(self, x):
        h = [0.0] * HIDDEN
        for k in range(HIDDEN):
            acc = self.b1[k]
            wk = self.W1[k]
            for i in range(IN_DIM):
                acc += wk[i] * x[i]
            h[k] = math.tanh(acc)
        z = self.b2
        for k in range(HIDDEN):
            z += self.w2[k] * h[k]
        return _sigmoid(z), h

    def _roll(self, prob, choose):
        """Walk the N decisions. `choose(p)` returns True for sign=+1.
        Returns (signs, per_step_examples)."""
        numbers, target = prob
        remainder = target
        signs, steps = [], []
        for t in range(N_NUMS):
            x = step_features(numbers, t, remainder)
            p, _ = self.forward(x)
            plus = choose(p)
            s = 1 if plus else -1
            signs.append(s)
            steps.append((x, 1.0 if plus else 0.0))
            remainder -= s * numbers[t]
        return signs, steps

    def sample(self, prob, r):
        return self._roll(prob, lambda p: r.random() < p)

    def greedy(self, prob):
        """Deterministic step-by-step reasoning — the INTERNALIZED skill."""
        signs, _ = self._roll(prob, lambda p: p >= 0.5)
        return signs

    # STEP 6 — weight update: imitate selected successful experience
    #   (rejection-sampling fine-tuning). Plain SGD on binary cross-entropy.
    def fit(self, data, epochs, lr, r):
        for _ in range(epochs):
            r.shuffle(data)
            for x, y in data:
                p, h = self.forward(x)
                g = p - y                       # dL/dz for BCE + sigmoid
                dh = [0.0] * HIDDEN
                for k in range(HIDDEN):
                    dh[k] = g * self.w2[k]
                    self.w2[k] -= lr * g * h[k]
                self.b2 -= lr * g
                for k in range(HIDDEN):
                    gk = dh[k] * (1.0 - h[k] * h[k])   # through tanh
                    wk = self.W1[k]
                    for i in range(IN_DIM):
                        wk[i] -= lr * gk * x[i]
                    self.b1[k] -= lr * gk


# ============================================================
# STEPS 3-5 — experience generation, self-scoring, selection
#   For each problem: sample K step-by-step attempts, keep the first the verifier
#   accepts. Its per-step (state, sign) decisions become training data the agent
#   MADE itself.
# ============================================================
def collect(policy, problems, r):
    pairs = {}
    successes = 0
    for prob in problems:
        for _ in range(K):                          # STEP 3: rollout
            signs, steps = policy.sample(prob, r)
            if reward(prob, signs) == 1:            # STEP 4: self-score + STEP 5: select
                successes += 1
                pairs[prob] = steps
                break
    return pairs, successes


def greedy_acc(policy, problems):
    ok = sum(reward(prob, policy.greedy(prob)) for prob in problems)
    return ok / len(problems)


# ============================================================
# STEP 7 — expert iteration: run the loop for many rounds, measuring the
#   HELD-OUT set (problems never trained on) every round.
# ============================================================
def main():
    seen = set()
    train, test = [], []
    while len(train) < N_TRAIN:
        p = make_problem(rng)
        if p not in seen:
            seen.add(p); train.append(p)
    while len(test) < N_TEST:
        p = make_problem(rng)
        if p not in seen:
            seen.add(p); test.append(p)

    policy = Policy(rng)
    buffer = {}                 # prob -> list of per-step (x, y); replay mitigates forgetting
    total_self_experiences = 0

    base = greedy_acc(policy, test)
    history = [(0, base, greedy_acc(policy, train))]
    print(f"round  0 | test(greedy) {base:5.1%} | train(greedy) {history[0][2]:5.1%}  [random init]")

    for it in range(1, ROUNDS + 1):
        pairs, succ = collect(policy, train, rng)              # steps 3-5
        for prob, steps in pairs.items():
            if prob not in buffer:        # keep FIRST solution -> stable training targets
                buffer[prob] = steps
        total_self_experiences += succ
        flat = [ex for steps in buffer.values() for ex in steps]
        policy.fit(flat, EPOCHS, LR, rng)                      # step 6
        te = greedy_acc(policy, test)                          # step 7: evaluate held-out
        tr = greedy_acc(policy, train)
        history.append((it, te, tr))
        print(f"round {it:2d} | test(greedy) {te:5.1%} | train(greedy) {tr:5.1%} "
              f"| solved {len(buffer):4d}/{N_TRAIN} | self-exp +{succ}")

    tail = history[-5:]                                   # average last 5 rounds (stable estimate)
    final = sum(te for (_, te, _) in tail) / len(tail)
    final_tr = sum(tr for (_, _, tr) in tail) / len(tail)
    gap = final_tr - final
    print("\n===== summary =====")
    print(f"human demonstrations used ......... 0")
    print(f"self-generated experiences used ... {total_self_experiences}")
    print(f"held-out greedy (last-5 avg): {base:.1%}  ->  {final:.1%}  "
          f"(x{(final/base) if base else float('inf'):.1f})")
    print(f"generalization gap (train-test): {gap:+.1%}")

    write_report(history, base, final, final_tr, total_self_experiences, gap)
    print(f"\nwrote {os.path.join(HERE, 'results.html')}")


# ============================================================
# STEP 8 — visualize: hand-drawn SVG learning curve + self-contained report.
#   No matplotlib; the SVG is built as a string.
# ============================================================
def _svg(history, baseline):
    W, H = 760, 360
    ml, mr, mt, mb = 56, 24, 28, 44
    pw, ph = W - ml - mr, H - mt - mb
    R = history[-1][0]
    def X(i): return ml + (pw * i / R if R else 0)
    def Y(v): return mt + ph * (1 - v)
    g = []
    for t in range(0, 11, 2):
        y = Y(t / 10)
        g.append(f'<line x1="{ml}" y1="{y:.1f}" x2="{ml+pw}" y2="{y:.1f}" stroke="#e6e3dc"/>')
        g.append(f'<text x="{ml-8}" y="{y+4:.1f}" text-anchor="end" font-size="11" fill="#6b6f76">{t*10}%</text>')
    for i in range(0, R + 1, max(1, R // 6)):
        g.append(f'<text x="{X(i):.1f}" y="{mt+ph+18:.1f}" text-anchor="middle" font-size="11" fill="#6b6f76">{i}</text>')
    te_series = [te for (_, te, _) in history]
    def ma(seq, w=3):
        out = []
        for i in range(len(seq)):
            lo = max(0, i - w + 1)
            out.append(sum(seq[lo:i + 1]) / (i - lo + 1))
        return out
    te_ma = ma(te_series)
    train_pts = " ".join(f"{X(i):.1f},{Y(tr):.1f}" for (i, te, tr) in history)
    ma_pts    = " ".join(f"{X(history[j][0]):.1f},{Y(te_ma[j]):.1f}" for j in range(len(history)))
    by = Y(baseline)
    dots = "".join(f'<circle cx="{X(i):.1f}" cy="{Y(te):.1f}" r="2.4" fill="#9cc6b3"/>' for (i, te, tr) in history)
    return f'''<svg viewBox="0 0 {W} {H}" width="100%" xmlns="http://www.w3.org/2000/svg" font-family="-apple-system,sans-serif">
<rect x="0" y="0" width="{W}" height="{H}" fill="#ffffff" rx="12"/>
{''.join(g)}
<line x1="{ml}" y1="{by:.1f}" x2="{ml+pw}" y2="{by:.1f}" stroke="#b5532a" stroke-width="1.5" stroke-dasharray="5 4"/>
<text x="{ml+pw}" y="{by-6:.1f}" text-anchor="end" font-size="11" fill="#b5532a">随机初始基线 {baseline:.0%}</text>
<polyline points="{train_pts}" fill="none" stroke="#dcc98a" stroke-width="1.6" stroke-dasharray="4 3"/>
<polyline points="{ma_pts}" fill="none" stroke="#1f6f4f" stroke-width="3"/>
{dots}
<text x="{ml+pw}" y="{mt+12:.1f}" text-anchor="end" font-size="12" fill="#1f6f4f" font-weight="700">留出测试集 · 趋势(滑动平均)</text>
<text x="{ml+pw}" y="{mt+30:.1f}" text-anchor="end" font-size="11.5" fill="#9cc6b3">○ 每轮原始值</text>
<text x="{ml+pw}" y="{mt+47:.1f}" text-anchor="end" font-size="11.5" fill="#c9a24a">- - 训练集</text>
<text x="{ml}" y="{H-8}" font-size="12" fill="#6b6f76">专家迭代轮次 →</text>
</svg>'''

def write_report(history, base, final, final_tr, self_exp, gap):
    svg = _svg(history, base)
    mult = f"×{final/base:.1f}" if base else "∞"
    rows = "".join(
        f"<tr><td>{i}</td><td>{te:.1%}</td><td>{tr:.1%}</td></tr>"
        for (i, te, tr) in history if i % max(1, len(history)//12) == 0 or i == history[-1][0]
    )
    doc = f'''<!DOCTYPE html><html lang="zh-CN"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>PoC 运行结果 · 经验驱动的持续学习</title>
<style>
:root{{--ink:#15171a;--muted:#6b6f76;--line:#e6e3dc;--accent:#1f6f4f;--accent2:#b5532a;--bg:#faf9f6}}
body{{margin:0;background:var(--bg);color:var(--ink);font-family:-apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif;line-height:1.7}}
.wrap{{max-width:820px;margin:0 auto;padding:56px 24px 80px}}
.kick{{font-size:12.5px;letter-spacing:.16em;text-transform:uppercase;color:var(--accent);font-weight:700;margin:0 0 12px}}
h1{{font-size:32px;margin:0 0 10px;font-weight:800;letter-spacing:-.01em}}
.sub{{color:var(--muted);margin:0 0 28px}}
.cards{{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin:24px 0}}
.card{{background:#fff;border:1px solid var(--line);border-radius:12px;padding:16px 14px;text-align:center}}
.card .v{{font-size:23px;font-weight:800;color:var(--accent)}}
.card .v.warn{{color:var(--accent2)}}
.card .l{{font-size:12px;color:var(--muted);margin-top:4px}}
.chart{{background:#fff;border:1px solid var(--line);border-radius:14px;padding:18px;margin:22px 0}}
.note{{background:#eaf5ef;border:1px solid #cfe6da;border-radius:12px;padding:16px 20px;margin:20px 0;font-size:15px}}
.note b{{color:var(--accent)}}
table{{width:100%;border-collapse:collapse;font-size:14px;background:#fff;border:1px solid var(--line);border-radius:10px;overflow:hidden;margin:16px 0}}
th,td{{padding:9px 12px;text-align:left;border-bottom:1px solid var(--line)}} thead th{{background:#f1efe9}}
tbody tr:last-child td{{border-bottom:none}}
code{{background:#eee9df;padding:1px 6px;border-radius:5px;font-size:.9em}}
a{{color:var(--accent)}}
@media(max-width:620px){{.cards{{grid-template-columns:repeat(2,1fr)}}}}
</style></head><body><div class="wrap">
<p class="kick">PoC 运行结果 · Live Result</p>
<h1>它真的从自己的经验里学会了推理</h1>
<p class="sub">±符号凑目标值任务 · 纯 Python 手写自回归 MLP · {ROUNDS} 轮专家迭代 · 全程 0 条人类示范</p>
<div class="cards">
  <div class="card"><div class="v">{base:.0%} → {final:.0%}</div><div class="l">留出集成功率 ({mult})</div></div>
  <div class="card"><div class="v">{final_tr:.0%}</div><div class="l">训练集成功率(拟合度)</div></div>
  <div class="card"><div class="v warn">0</div><div class="l">人类示范条数</div></div>
  <div class="card"><div class="v">{self_exp:,}</div><div class="l">自生成经验条数</div></div>
</div>
<div class="chart">{svg}</div>
<div class="note">
<b>这张图证明了什么:</b> 绿线(从没训练过的题)从随机基线 {base:.0%} 一路爬到 {final:.0%}——
而训练它的<b>每一条数据,都是模型自己一步步试出来、再被验证器判对的</b>,没有任何人类给过答案。
留出集与训练集几乎贴合(泛化间隙 {gap:+.0%}),说明它学到的是<b>可迁移的解题策略,而不是死记硬背</b>。
这就是"用 → 评 → 筛 → 炼"闭环在最小尺度上的真实运转:<b>经验,而非人类数据,成了能力的燃料。</b>
</div>
<table><thead><tr><th>轮次</th><th>留出集(greedy)</th><th>训练集(greedy)</th></tr></thead><tbody>{rows}</tbody></table>
<p style="color:var(--muted);font-size:13px">复现:<code>python3 selflearn/train.py</code> · 随机种子 {SEED} · 返回 <a href="../experience-learning.html">技术文档</a></p>
</div></body></html>'''
    with open(os.path.join(HERE, "results.html"), "w") as f:
        f.write(doc)


if __name__ == "__main__":
    main()
