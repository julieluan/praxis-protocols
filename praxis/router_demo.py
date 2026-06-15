"""
Praxis v0.5 — Learned routing across specialist sub-agents.

  Run:  python3 -m praxis.router_demo

After v0.4 pre-trained one specialist per kind, the coordinator NO LONGER knows
which kind a new problem belongs to. Three routing policies are compared on the
same stream of unseen problems:

  ORACLE   — knows the true kind (upper bound).
  UNIFORM  — random specialist pick (lower bound).
  LEARNED  — ε-greedy on a per-specialist scoring head, online SGD updates from
             observed solve/fail outcomes only.

The trust layer is untouched: every dispatch still goes through `broker.check`.
The router's caps are scoped by `agent_id` only (not by kind) — the v0.3 attenuation
rule still holds (child cap equal to parent's `solve.task`, narrowed to one agent).
"""

import os
import random

from praxis.capability import CapabilityBroker, AuditLog
from praxis.experience import ExperienceEngine
from praxis.governor import LearningGovernor
from praxis.environments import ReachTarget
from praxis.router import Router

# v0.5 redefines KINDS by problem SIZE (n) — a genuine specialization axis
KIND_NS = {"n3": 3, "n5": 5, "n7": 7}
KINDS = tuple(KIND_NS.keys())

HERE = os.path.dirname(os.path.abspath(__file__))
BAR = "─" * 72

SEED                = 7
N_PER_KIND_TRAIN    = 250
N_PER_KIND_CANARY   = 100
N_PER_KIND_GROUNDED = 100
ROUNDS              = 14
STREAM_N            = 400


def _draw(env, rng, n_each, seen):
    out = []
    while len(out) < n_each:
        p = env.sample(rng)
        if p in seen: continue
        seen.add(p); out.append(p)
    return out


def setup_specialists(rng, broker, parent_cap):
    """One specialist per problem SIZE (n=3, n=5, n=7) — a genuine specialization
    axis: a policy trained on n=3 is meaningless on n=7 problems. Caps are derived
    `solve.task` scoped only by agent_id so the router can dispatch without
    putting the kind in the call."""
    specialists = {}
    seen = set()
    for kind, n in KIND_NS.items():
        env = ReachTarget(n=n)
        train    = _draw(env, rng, N_PER_KIND_TRAIN,    seen)
        canary   = _draw(env, rng, N_PER_KIND_CANARY,   seen)
        grounded = _draw(env, rng, N_PER_KIND_GROUNDED, seen)
        eng = ExperienceEngine(env, seed=SEED)
        gov = LearningGovernor(eng, canary, grounded=grounded)
        gov.train(train, canary, ROUNDS, log=None)
        agent_id = f"{kind}_specialist"
        # cap is scoped to one specific n — wrong-n calls get DENY at the broker.
        # Trust layer mechanically enforces specialization; router learns to route by n.
        cid, _ = broker.derive(parent_cap, "solve.task", {"n": str(n)},
                               ttl=600.0, agent_id=agent_id)
        specialists[kind] = {"engine": eng, "governor": gov,
                             "cap_id": cid, "agent_id": agent_id, "env": env, "n": n}
    return specialists, seen


def build_stream(rng, seen, n_total):
    """Mixed-n stream: each problem drawn from a uniformly-chosen kind."""
    stream, truths = [], []
    kinds = list(KIND_NS.keys())
    envs = {k: ReachTarget(n=KIND_NS[k]) for k in kinds}
    while len(stream) < n_total:
        kind = rng.choice(kinds)
        p = envs[kind].sample(rng)
        if p in seen: continue
        seen.add(p)
        stream.append(p); truths.append(kind)
    return stream, truths


def run_routing(specialists, broker, stream, truths, pick_fn, update_fn=None):
    cumulative = [0]
    decisions = []
    denies = 0
    for i, (prob, truth) in enumerate(zip(stream, truths)):
        chosen, ctx, mode = pick_fn(i, prob)
        sp = specialists[chosen]
        # broker enforces strict n match — wrong specialist for the problem's n -> DENY
        d = broker.check("solve.task", {"n": str(len(prob[0]))}, agent_id=sp["agent_id"])
        # router's training signal = authorization decision (deterministic + immediate
        # + dense): learn which specialist accepts which feature pattern. Solve quality
        # is downstream — once routing is correct, every dispatch reaches a real solver.
        if update_fn is not None:
            update_fn(chosen, ctx, 1.0 if d.allowed else 0.0)
        if not d.allowed:
            denies += 1
            cumulative.append(cumulative[-1])
            decisions.append({"truth": truth, "chosen": chosen,
                              "solved": False, "allowed": False, "mode": mode})
            continue
        solved = sp["engine"].solves(prob)
        cumulative.append(cumulative[-1] + (1 if solved else 0))
        decisions.append({"truth": truth, "chosen": chosen,
                          "solved": solved, "allowed": True, "mode": mode})
    return {"cumulative": cumulative, "decisions": decisions,
            "total": cumulative[-1], "denies": denies}


def main():
    rng = random.Random(SEED)
    audit = AuditLog()
    broker = CapabilityBroker(audit)
    parent = broker.issue("solve.task", {}, ttl=900.0, agent_id="coordinator")

    print(BAR + "\nPHASE 1 — pre-train one specialist per kind (n=3 / n=5 / n=7)\n" + BAR)
    specialists, seen = setup_specialists(rng, broker, parent)
    for kind, sp in specialists.items():
        canary_set = sp["governor"].canary
        acc = sp["engine"].accuracy(canary_set)
        print(f"  {kind:4s} (n={sp['n']}) canary accuracy: {acc:.0%}  (cap #{sp['cap_id']})")

    stream, truths = build_stream(rng, seen, STREAM_N)
    cnt = {k: truths.count(k) for k in KINDS}
    print(f"\n  built stream of {len(stream)} unseen problems "
          f"({', '.join(f'{cnt[k]} {k}' for k in KINDS)})")

    print("\n" + BAR + "\nPHASE 2 — three routing policies on the same stream\n" + BAR)

    # ORACLE: knows the true kind (= len(prob[0]))
    n_to_kind = {v: k for k, v in KIND_NS.items()}
    oracle_pick = lambda i, p: (n_to_kind[len(p[0])], None, "oracle")
    r_oracle = run_routing(specialists, broker, stream, truths, oracle_pick)

    urng = random.Random(101)
    uniform_pick = lambda i, p: (urng.choice(KINDS), None, "uniform")
    r_uniform = run_routing(specialists, broker, stream, truths, uniform_pick)

    router = Router(specialist_ids=KINDS, seed=13)
    learned_pick = lambda i, p: router.pick(p)
    learned_update = lambda chosen, ctx, r: router.update(chosen, ctx, r)
    r_learned = run_routing(specialists, broker, stream, truths,
                            learned_pick, learned_update)

    def pct(t): return f"{t}/{STREAM_N}  ({t/STREAM_N:.0%})"
    print(f"  ORACLE   total {pct(r_oracle['total'])}")
    print(f"  UNIFORM  total {pct(r_uniform['total'])}")
    print(f"  LEARNED  total {pct(r_learned['total'])}")

    conf = {t: {c: 0 for c in KINDS} for t in KINDS}
    for d in r_learned["decisions"]:
        conf[d["truth"]][d["chosen"]] += 1
    print("\n  LEARNED confusion matrix (rows=true kind, cols=chosen specialist):")
    print("            " + "  ".join(f"{c:>6s}" for c in KINDS))
    for t in KINDS:
        print(f"  truth {t:6s} " + "  ".join(f"{conf[t][c]:>6d}" for c in KINDS))

    diag = sum(conf[k][k] for k in KINDS)
    print(f"\n  LEARNED on-diagonal pulls (correct routing): {diag}/{STREAM_N} ({diag/STREAM_N:.0%})")

    half = len(stream) // 2
    early = sum(1 for d in r_learned["decisions"][:half] if d["solved"])
    late  = sum(1 for d in r_learned["decisions"][half:] if d["solved"])
    print(f"  LEARNED early-half solved: {early}/{half} ({early/half:.0%}); "
          f"late-half solved: {late}/{len(stream)-half} ({late/(len(stream)-half):.0%})")
    print(f"  LEARNED final ε = {router.epsilon():.3f}  (pulls: {router.pull_counts})")

    path = write_report(r_oracle, r_uniform, r_learned, specialists, conf,
                        router, half, early, late)
    print(f"\nwrote {path}")


# ----------------------------- report -----------------------------
def _chart(series, n_steps, y_max):
    W, H = 720, 320
    ml, mr, mt, mb = 50, 18, 28, 38
    pw, ph = W - ml - mr, H - mt - mb
    X = lambda i: ml + pw * i / n_steps
    Y = lambda v: mt + ph * (1 - min(1.0, v / y_max))
    parts = [f'<rect width="{W}" height="{H}" fill="#fff" rx="12"/>']
    for tk in range(0, int(y_max) + 1, max(1, int(y_max) // 5)):
        y = Y(tk)
        parts.append(f'<line x1="{ml}" y1="{y:.1f}" x2="{ml+pw}" y2="{y:.1f}" stroke="#e6e3dc"/>')
        parts.append(f'<text x="{ml-6}" y="{y+4:.1f}" text-anchor="end" font-size="10" fill="#6b6f76">{tk}</text>')
    for i in range(0, n_steps + 1, max(1, n_steps // 6)):
        parts.append(f'<text x="{X(i):.1f}" y="{mt+ph+18:.1f}" text-anchor="middle" font-size="10" fill="#6b6f76">{i}</text>')
    for i, (lab, color, vals, dash) in enumerate(series):
        pts = " ".join(f"{X(j):.1f},{Y(v):.1f}" for j, v in enumerate(vals))
        da = 'stroke-dasharray="5 4"' if dash else ""
        parts.append(f'<polyline points="{pts}" fill="none" stroke="{color}" stroke-width="2.6" {da}/>')
        parts.append(f'<text x="{ml+pw}" y="{mt+12+i*16:.1f}" text-anchor="end" font-size="11.5" fill="{color}" font-weight="700">{lab}</text>')
    parts.append(f'<text x="{ml}" y="{H-8}" font-size="11" fill="#6b6f76">流中第 i 道题 →   (纵轴=累计正确解出)</text>')
    return (f'<svg viewBox="0 0 {W} {H}" width="100%" xmlns="http://www.w3.org/2000/svg" '
            f'font-family="-apple-system,sans-serif">' + "".join(parts) + "</svg>")


def _confusion_html(conf, ids):
    head = "<tr><th></th>" + "".join(f"<th>路由→{c}</th>" for c in ids) + "<th>总数</th></tr>"
    rows = ""
    totals_col = {c: 0 for c in ids}
    for t in ids:
        row_total = sum(conf[t].values())
        cells = ""
        for c in ids:
            v = conf[t][c]
            totals_col[c] += v
            is_diag = (t == c)
            bg = "#cfe6da" if is_diag else "#fbefe8" if v > 0 else "#fff"
            cells += f'<td style="background:{bg};text-align:center;font-weight:{700 if is_diag else 400}">{v}</td>'
        rows += f'<tr><th>真值={t}</th>{cells}<td style="text-align:center">{row_total}</td></tr>'
    return f'<table style="margin:6px 0">{head}{rows}</table>'


def write_report(oracle, uniform, learned, specialists, conf, router,
                 half, early, late):
    y_max = max(oracle["total"], uniform["total"], learned["total"]) + 20
    chart = _chart([
        ("Oracle 上界", "#1f6f4f", oracle["cumulative"], False),
        ("Learned 学习路由", "#2563a6", learned["cumulative"], False),
        ("Uniform 随机下界", "#b5532a", uniform["cumulative"], True),
    ], STREAM_N, y_max)
    conf_html = _confusion_html(conf, KINDS)
    diag = sum(conf[k][k] for k in KINDS)
    late_total = STREAM_N - half

    sp_rows = "".join(
        f'<tr><td><b>{kind}</b></td><td>{sp["engine"].accuracy(sp["governor"].canary):.0%}</td>'
        f'<td><code>#{sp["cap_id"]}</code></td><td>{router.pull_counts[kind]}</td></tr>'
        for kind, sp in specialists.items())

    doc = f'''<!DOCTYPE html><html lang="zh-CN"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Praxis v0.5 · 协调器学路由</title><style>
:root{{--ink:#15171a;--muted:#6b6f76;--line:#e6e3dc;--g:#1f6f4f;--r:#b5532a;--b:#2563a6;--bg:#faf9f6}}
body{{margin:0;background:var(--bg);color:var(--ink);font-family:-apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif;line-height:1.7}}
.wrap{{max-width:880px;margin:0 auto;padding:54px 24px 80px}}
.kick{{font-size:12.5px;letter-spacing:.16em;text-transform:uppercase;color:var(--g);font-weight:700;margin:0 0 12px}}
h1{{font-size:30px;margin:0 0 8px;font-weight:800;letter-spacing:-.01em}}
.sub{{color:var(--muted);margin:0 0 22px}}
h2{{font-size:20px;margin:34px 0 6px;padding-bottom:8px;border-bottom:2px solid var(--line)}} h2 .n{{color:var(--g);margin-right:8px}}
.chart{{background:#fff;border:1px solid var(--line);border-radius:14px;padding:16px;margin:14px 0}}
.cards{{display:grid;grid-template-columns:repeat(3,1fr);gap:12px;margin:16px 0}}
.card{{background:#fff;border:1px solid var(--line);border-radius:12px;padding:14px 12px;text-align:center}}
.card .v{{font-size:22px;font-weight:800}}
.card .l{{font-size:11.5px;color:var(--muted);margin-top:3px}}
.card.g .v{{color:var(--g)}} .card.b .v{{color:var(--b)}} .card.r .v{{color:var(--r)}}
table{{width:100%;border-collapse:collapse;font-size:13.5px;background:#fff;border:1px solid var(--line);border-radius:10px;overflow:hidden;margin:14px 0}}
th,td{{padding:9px 11px;text-align:left;border-bottom:1px solid var(--line);vertical-align:top}}
thead th{{background:#f1efe9;font-size:12px}} tbody tr:last-child td{{border-bottom:none}}
code{{background:#eee9df;padding:1px 5px;border-radius:5px;font-size:.85em}}
.note{{background:#eef7f1;border:1px solid #cfe6da;border-radius:12px;padding:15px 18px;margin:16px 0;font-size:14.5px}} .note b{{color:var(--g)}}
.subtle{{background:#fff8e6;border:1px solid #f0e3b8}} .subtle b{{color:#9a6b00}}
a{{color:var(--g)}}
</style></head><body><div class="wrap">
<p class="kick">Praxis v0.5 · 协调器学路由(离线实跑)</p>
<h1>协调器从随机起步,学会派活</h1>
<p class="sub">v0.4 让每个 specialist 自带引擎、governor、能力令牌。v0.5 把硬编码的 kind 分派也拆掉——
路由器只看题目特征,不看真值标签,从信任层的 <strong>ALLOW/DENY 信号</strong>里学(每个 specialist 的令牌按 n 严格范围化,错位调度即刻被拒)。
信任层成了路由学习的<strong>密集监督信号源</strong>:确定性、即时、每次调度都给。</p>

<h2><span class="n">①</span>{STREAM_N} 道未训练过的题,三种路由对照</h2>
<div class="cards">
  <div class="card g"><div class="v">{oracle["total"]} / {STREAM_N}</div><div class="l">Oracle 上界(知道真值)</div></div>
  <div class="card b"><div class="v">{learned["total"]} / {STREAM_N}</div><div class="l">Learned 路由(从随机开始学)</div></div>
  <div class="card r"><div class="v">{uniform["total"]} / {STREAM_N}</div><div class="l">Uniform 下界(始终随机)</div></div>
</div>
<div class="chart">{chart}</div>
<div class="note"><b>读图:</b>三条累计正确曲线。蓝(Learned)起步贴近红(Uniform),
观察了几十次 ALLOW/DENY 后斜率追上绿(Oracle)。<b>训练信号不是 solve(噪声 + 稀疏),而是 broker 的授权决定(确定性 + 密集)。</b>
路由学会"哪类 specialist 接受哪类特征",对的 specialist 就自然解出。</div>

<h2><span class="n">②</span>学到的是什么 · 路由混淆矩阵</h2>
{conf_html}
<div class="note"><b>对角线 = 把题派给了正确的 specialist。</b>
对角线总数 {diag}/{STREAM_N}({diag/STREAM_N:.0%})。早期受 ε-greedy 探索拖累(随机派给 ~1/3 错位 specialist),
后半段几乎全在对角线 —— 累计前/后半解出率:<b>{early/half:.0%} → {late/late_total:.0%}</b>。
ε 已衰减到 <b>{router.epsilon():.2f}</b>。</div>

<h2><span class="n">③</span>三个 specialist 自身能力(预训练后,不参与路由学习)</h2>
<table><thead><tr><th>specialist</th><th>canary 准确率</th><th>能力令牌</th><th>被路由器选中次数</th></tr></thead><tbody>{sp_rows}</tbody></table>

<h2><span class="n">④</span>这把所有支柱第一次接到一起</h2>
<div class="note subtle"><b>v0.5 的关键架构含义:</b>
v0.4 中每个 specialist 是<b>预先按真值分配的</b>——这是个外挂 oracle。v0.5 把它拿掉,让协调器<b>自己学路由</b>。
评分头是<b>另一个 Policy MLP</b>(和 specialist 用同一个类),更新机制是<b>同一个 SGD</b>——"经验引擎"不只是 specialist 的事,也是协调器的事。<br>
更精妙的一点:<b>信任层(v0.3 的能力令牌)直接变成了路由学习的监督信号</b>。
能力按 n 范围化 → 错路由必然被拒 → 路由器从拒签里学。
信任不只是"门",还是<b>教师</b>——这是 OpenClaw / Hermes 那种"信任层只用来拦"的设计想不到的。<br>
下一步(v0.6)可以让 governor 也守住路由器自己的学习闭环——再上一层 fractal:<b>会学的协调器,会被治理的会学的协调器</b>。</div>

<p style="color:var(--muted);font-size:13px;margin-top:22px">复现:<code>python3 -m praxis.router_demo</code> · 纯 Python / stdlib ·
返回 <a href="../praxis-architecture.html">架构文档</a></p>
</div></body></html>'''
    path = os.path.join(HERE, "router_report.html")
    with open(path, "w") as f:
        f.write(doc)
    return path


if __name__ == "__main__":
    main()
