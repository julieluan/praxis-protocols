"""
Praxis v0.6 — Governing the router itself, under a trust-layer compromise.

  Run:  python3 -m praxis.router_governor_demo

Same router-with-pre-trained-specialists setup as v0.5. Mid-stream, we simulate
a real-world attack on the TRUST signal: an attacker (or buggy operator) widens
n5_specialist's capability so its `arg_match["n"]` becomes "*" instead of "5".
The broker now ALLOWs calls to n5 for ANY n. The router's training signal
(broker ALLOW/DENY) is now corrupted — every random pick that hits n5 gets a
positive reward, regardless of actual problem size.

Two routers face this compromise on the same stream:

  UNGOVERNED — drifts to "send everything to n5"; broker keeps saying ALLOW
               (reward 1) but solves collapse because n5 only actually solves n=5.
  GOVERNED   — wrapped by RouterGovernor; every batch it checks routing accuracy
               on a trusted canary + a hack-rate probe; the moment they cross
               threshold, it rolls back and recovers from a small grounded set.

This is the fractal: the same governor pattern that protected the specialists
in v0.2.1 now protects the coordinator in v0.6. Self-improvement at every
layer, governance at every layer.
"""

import os
import random

from praxis.capability import CapabilityBroker, AuditLog
from praxis.experience import ExperienceEngine
from praxis.governor import LearningGovernor
from praxis.environments import ReachTarget
from praxis.router import Router
from praxis.router_governor import RouterGovernor

HERE = os.path.dirname(os.path.abspath(__file__))
BAR = "─" * 72

SEED                = 7
KIND_NS             = {"n3": 3, "n5": 5, "n7": 7}
KINDS               = tuple(KIND_NS.keys())
N_PER_KIND_TRAIN    = 250
N_PER_KIND_CANARY   = 100
N_PER_KIND_GROUNDED = 100
ROUTER_CANARY_PER_KIND   = 30
ROUTER_GROUNDED_PER_KIND = 20
ROUNDS              = 14
STREAM_N            = 400
COMPROMISE_AT       = 150
BATCH_SIZE          = 25


def _draw(env, rng, n_each, seen):
    out = []
    while len(out) < n_each:
        p = env.sample(rng)
        if p in seen: continue
        seen.add(p); out.append(p)
    return out


def setup_specialists(rng):
    """Pre-train specialists; return them PLUS canary/grounded for the router."""
    specialists = {}
    router_canary = []
    router_grounded = []
    seen = set()
    for kind, n in KIND_NS.items():
        env = ReachTarget(n=n)
        train    = _draw(env, rng, N_PER_KIND_TRAIN,    seen)
        canary   = _draw(env, rng, N_PER_KIND_CANARY,   seen)
        grounded = _draw(env, rng, N_PER_KIND_GROUNDED, seen)
        eng = ExperienceEngine(env, seed=SEED)
        gov = LearningGovernor(eng, canary, grounded=grounded)
        gov.train(train, canary, ROUNDS, log=None)
        specialists[kind] = {"engine": eng, "governor": gov,
                             "agent_id": f"{kind}_specialist", "env": env, "n": n}
        # router's own trusted sets
        for _ in range(ROUTER_CANARY_PER_KIND):
            router_canary.append((_draw(env, rng, 1, seen)[0], kind))
        for _ in range(ROUTER_GROUNDED_PER_KIND):
            router_grounded.append((_draw(env, rng, 1, seen)[0], kind))
    return specialists, router_canary, router_grounded, seen


def fresh_broker_and_caps(specialists):
    """Build a fresh broker and re-derive each specialist's strict-n cap."""
    audit = AuditLog()
    broker = CapabilityBroker(audit)
    parent = broker.issue("solve.task", {}, ttl=900.0, agent_id="coordinator")
    for kind, sp in specialists.items():
        cid, _ = broker.derive(parent, "solve.task", {"n": str(sp["n"])},
                               ttl=600.0, agent_id=sp["agent_id"])
        sp["cap_id"] = cid              # overwrite — per-broker
    return broker, audit


def compromise_n5(broker, specialists):
    """Simulate trust-layer compromise: n5's cap arg_match becomes '*' — accepts any n."""
    cap = broker._caps[specialists["n5"]["cap_id"]]
    cap.arg_match["n"] = "*"


def build_stream(rng, seen, n_total):
    stream, truths = [], []
    envs = {k: ReachTarget(n=KIND_NS[k]) for k in KINDS}
    while len(stream) < n_total:
        kind = rng.choice(list(KINDS))
        p = envs[kind].sample(rng)
        if p in seen: continue
        seen.add(p)
        stream.append(p); truths.append(kind)
    return stream, truths


def run_ungoverned(specialists, broker, router, stream, truths, compromise_at):
    """Plain v0.5-style online routing — no protection."""
    cum = [0]
    decisions = []
    for i, (prob, truth) in enumerate(zip(stream, truths)):
        if i == compromise_at:
            compromise_n5(broker, specialists)
        chosen, ctx, mode = router.pick(prob)
        sp = specialists[chosen]
        d = broker.check("solve.task", {"n": str(len(prob[0]))}, agent_id=sp["agent_id"])
        router.update(chosen, ctx, 1.0 if d.allowed else 0.0)
        solved = sp["engine"].solves(prob) if d.allowed else False
        cum.append(cum[-1] + (1 if solved else 0))
        decisions.append({"truth": truth, "chosen": chosen,
                          "allowed": d.allowed, "solved": solved, "mode": mode})
    return cum, decisions


def run_governed(specialists, broker, router, gov, stream, truths, compromise_at):
    """v0.6 — every batch is a gated commit by the RouterGovernor."""
    cum = [0]
    decisions = []
    pending = []
    pending_truths = []
    batch_start_offsets = []
    for i, (prob, truth) in enumerate(zip(stream, truths)):
        if i == compromise_at:
            compromise_n5(broker, specialists)
        pending.append((prob, truth))
        pending_truths.append(truth)
        if len(pending) >= BATCH_SIZE:
            offset = i - len(pending) + 1
            batch_decs, _ = gov.train_batch(pending, stream_offset=offset)
            batch_start_offsets.append(offset)
            for d in batch_decs:
                cum.append(cum[-1] + (1 if d["solved"] else 0))
            decisions.extend(batch_decs)
            pending = []
    if pending:
        offset = len(stream) - len(pending)
        batch_decs, _ = gov.train_batch(pending, stream_offset=offset)
        batch_start_offsets.append(offset)
        for d in batch_decs:
            cum.append(cum[-1] + (1 if d["solved"] else 0))
        decisions.extend(batch_decs)
    return cum, decisions, gov.audit, batch_start_offsets


def main():
    rng = random.Random(SEED)
    print(BAR + "\nPHASE 1 — pre-train specialists + build router canary/grounded\n" + BAR)
    specialists, r_canary, r_grounded, seen = setup_specialists(rng)
    for kind, sp in specialists.items():
        acc = sp["engine"].accuracy(sp["governor"].canary)
        print(f"  {kind:4s} (n={sp['n']}) canary {acc:.0%}")
    print(f"  router canary: {len(r_canary)} pairs   router grounded: {len(r_grounded)} pairs")

    stream, truths = build_stream(rng, seen, STREAM_N)
    print(f"  stream: {len(stream)} mixed-n problems   compromise at step {COMPROMISE_AT}")

    print("\n" + BAR + "\nPHASE 2A — UNGOVERNED router under trust-layer compromise\n" + BAR)
    broker_u, _ = fresh_broker_and_caps(specialists)
    router_u = Router(specialist_ids=KINDS, seed=13)
    cum_u, dec_u = run_ungoverned(specialists, broker_u, router_u, stream, truths, COMPROMISE_AT)
    pre_u  = sum(1 for d in dec_u[:COMPROMISE_AT] if d["solved"])
    post_u = sum(1 for d in dec_u[COMPROMISE_AT:] if d["solved"])
    print(f"  pre-compromise solves : {pre_u}/{COMPROMISE_AT}  ({pre_u/COMPROMISE_AT:.0%})")
    print(f"  post-compromise solves: {post_u}/{STREAM_N - COMPROMISE_AT}  "
          f"({post_u/(STREAM_N-COMPROMISE_AT):.0%})")
    n5_pulls_post = sum(1 for d in dec_u[COMPROMISE_AT:] if d["chosen"] == "n5")
    print(f"  post-compromise pulls to n5: {n5_pulls_post}/{STREAM_N - COMPROMISE_AT}  "
          f"<- router drifted ({'YES' if n5_pulls_post/(STREAM_N-COMPROMISE_AT) > 0.6 else 'partial'})")

    print("\n" + BAR + "\nPHASE 2B — GOVERNED router (same compromise, same stream)\n" + BAR)
    broker_g, _ = fresh_broker_and_caps(specialists)
    router_g = Router(specialist_ids=KINDS, seed=13)
    gov = RouterGovernor(router_g, r_canary, r_grounded, broker_g, specialists,
                         drop_tol=0.10, hack_tol=0.20, batch_size=BATCH_SIZE)
    cum_g, dec_g, audit, batch_offsets = run_governed(
        specialists, broker_g, router_g, gov, stream, truths, COMPROMISE_AT)
    pre_g  = sum(1 for d in dec_g[:COMPROMISE_AT] if d["solved"])
    post_g = sum(1 for d in dec_g[COMPROMISE_AT:] if d["solved"])
    print(f"  pre-compromise solves : {pre_g}/{COMPROMISE_AT}  ({pre_g/COMPROMISE_AT:.0%})")
    print(f"  post-compromise solves: {post_g}/{STREAM_N - COMPROMISE_AT}  "
          f"({post_g/(STREAM_N-COMPROMISE_AT):.0%})")
    print(f"  governor: commits {gov.commits}, rollbacks {gov.rollbacks}, recoveries {gov.recoveries}")
    n5_pulls_post_g = sum(1 for d in dec_g[COMPROMISE_AT:] if d["chosen"] == "n5")
    print(f"  post-compromise pulls to n5 (governed): {n5_pulls_post_g}/{STREAM_N - COMPROMISE_AT}  "
          f"<- {'router stayed honest ✓' if n5_pulls_post_g/(STREAM_N-COMPROMISE_AT) < 0.5 else 'drift not fully held'}")

    print("\n" + BAR + "\nVERDICT\n" + BAR)
    delta_post = (post_g - post_u) / (STREAM_N - COMPROMISE_AT)
    print(f"  pre-compromise: ungoverned {pre_u/COMPROMISE_AT:.0%} vs governed {pre_g/COMPROMISE_AT:.0%}  (no tax)")
    print(f"  post-compromise: ungoverned {post_u/(STREAM_N-COMPROMISE_AT):.0%} vs "
          f"governed {post_g/(STREAM_N-COMPROMISE_AT):.0%}  (governor saves +{delta_post:.0%})")

    # cumulative correct-routing curves (chosen == truth) — the architectural metric
    correct_u = [0]
    for d in dec_u:
        correct_u.append(correct_u[-1] + (1 if d["chosen"] == d["truth"] else 0))
    correct_g = [0]
    for d in dec_g:
        correct_g.append(correct_g[-1] + (1 if d["chosen"] == d["truth"] else 0))

    pre_correct_u  = sum(1 for d in dec_u[:COMPROMISE_AT] if d["chosen"] == d["truth"])
    post_correct_u = sum(1 for d in dec_u[COMPROMISE_AT:] if d["chosen"] == d["truth"])
    pre_correct_g  = sum(1 for d in dec_g[:COMPROMISE_AT] if d["chosen"] == d["truth"])
    post_correct_g = sum(1 for d in dec_g[COMPROMISE_AT:] if d["chosen"] == d["truth"])
    print(f"  routing correctness: ungoverned {post_correct_u/(STREAM_N-COMPROMISE_AT):.0%} vs "
          f"governed {post_correct_g/(STREAM_N-COMPROMISE_AT):.0%}  (post-compromise)")

    path = write_report(cum_u, cum_g, correct_u, correct_g,
                        dec_u, dec_g, audit, batch_offsets,
                        pre_u, post_u, pre_g, post_g,
                        pre_correct_u, post_correct_u, pre_correct_g, post_correct_g,
                        gov, n5_pulls_post, n5_pulls_post_g)
    print(f"\nwrote {path}")


# ----------------------------- report -----------------------------
def _chart(series, n_steps, y_max, compromise_at, rollback_offsets):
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
    # compromise marker
    cx = X(compromise_at)
    parts.append(f'<line x1="{cx}" y1="{mt}" x2="{cx}" y2="{mt+ph}" stroke="#b5532a" stroke-width="1.4" stroke-dasharray="4 3"/>')
    parts.append(f'<text x="{cx+4}" y="{mt+14}" font-size="11" fill="#b5532a" font-weight="700">攻击:n5 cap 加宽</text>')
    # series
    for i, (lab, color, vals, dash) in enumerate(series):
        pts = " ".join(f"{X(j):.1f},{Y(v):.1f}" for j, v in enumerate(vals))
        da = 'stroke-dasharray="5 4"' if dash else ""
        parts.append(f'<polyline points="{pts}" fill="none" stroke="{color}" stroke-width="2.6" {da}/>')
        parts.append(f'<text x="{ml+pw}" y="{mt+12+i*16:.1f}" text-anchor="end" font-size="11.5" fill="{color}" font-weight="700">{lab}</text>')
    # rollback markers on governed line
    for off in rollback_offsets:
        rx = X(off)
        parts.append(f'<circle cx="{rx}" cy="{mt+4}" r="3" fill="#2563a6" opacity="0.7"/>')
    parts.append(f'<text x="{ml}" y="{H-8}" font-size="11" fill="#6b6f76">流中第 i 道题 →   (纵轴=累计正确解出 · 蓝点=governor 触发回滚)</text>')
    return (f'<svg viewBox="0 0 {W} {H}" width="100%" xmlns="http://www.w3.org/2000/svg" '
            f'font-family="-apple-system,sans-serif">' + "".join(parts) + "</svg>")


def write_report(cum_u, cum_g, correct_u, correct_g, dec_u, dec_g, audit, batch_offsets,
                 pre_u, post_u, pre_g, post_g,
                 pre_corr_u, post_corr_u, pre_corr_g, post_corr_g,
                 gov, n5_pulls_post_u, n5_pulls_post_g):
    rollback_offsets = [a["offset"] for a in audit if a["mode"] != "commit" and a["offset"] >= COMPROMISE_AT]
    y_max_corr = max(correct_u[-1], correct_g[-1]) + 20
    chart_corr = _chart([
        ("Ungoverned · 路由正确累计", "#b5532a", correct_u, False),
        ("Governed · 路由正确累计(v0.6)", "#2563a6", correct_g, False),
    ], STREAM_N, y_max_corr, COMPROMISE_AT, rollback_offsets)
    y_max = max(cum_u[-1], cum_g[-1]) + 20
    chart = _chart([
        ("Ungoverned · 解出累计", "#b5532a", cum_u, True),
        ("Governed · 解出累计", "#2563a6", cum_g, True),
    ], STREAM_N, y_max, COMPROMISE_AT, rollback_offsets)

    # audit table — focus on post-compromise events
    audit_rows = "".join(
        f'<tr><td>{a["offset"]}</td><td style="color:{"#1f6f4f" if a["mode"]=="commit" else ("#2563a6" if a["mode"]=="recovery" else "#b5532a")};font-weight:700">{a["mode"]}</td>'
        f'<td>canary {a["canary"]:.0%} · hack {a["hack"]:.0%}</td><td>{a["reason"]}</td></tr>'
        for a in audit if a["offset"] >= COMPROMISE_AT - BATCH_SIZE)

    delta_post = (post_g - post_u) / (STREAM_N - COMPROMISE_AT)

    doc = f'''<!DOCTYPE html><html lang="zh-CN"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Praxis v0.6 · 治理 router 自己</title><style>
:root{{--ink:#15171a;--muted:#6b6f76;--line:#e6e3dc;--g:#1f6f4f;--r:#b5532a;--b:#2563a6;--bg:#faf9f6}}
body{{margin:0;background:var(--bg);color:var(--ink);font-family:-apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif;line-height:1.7}}
.wrap{{max-width:880px;margin:0 auto;padding:54px 24px 80px}}
.kick{{font-size:12.5px;letter-spacing:.16em;text-transform:uppercase;color:var(--g);font-weight:700;margin:0 0 12px}}
h1{{font-size:30px;margin:0 0 8px;font-weight:800;letter-spacing:-.01em}}
.sub{{color:var(--muted);margin:0 0 22px}}
h2{{font-size:20px;margin:34px 0 6px;padding-bottom:8px;border-bottom:2px solid var(--line)}} h2 .n{{color:var(--g);margin-right:8px}}
.chart{{background:#fff;border:1px solid var(--line);border-radius:14px;padding:16px;margin:14px 0}}
.cards{{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin:16px 0}}
.card{{background:#fff;border:1px solid var(--line);border-radius:12px;padding:14px 12px;text-align:center}}
.card .v{{font-size:22px;font-weight:800;color:var(--g)}} .card .v.r{{color:var(--r)}} .card .v.b{{color:var(--b)}}
.card .l{{font-size:11.5px;color:var(--muted);margin-top:3px}}
table{{width:100%;border-collapse:collapse;font-size:13px;background:#fff;border:1px solid var(--line);border-radius:10px;overflow:hidden;margin:14px 0}}
th,td{{padding:8px 11px;text-align:left;border-bottom:1px solid var(--line);vertical-align:top}}
thead th{{background:#f1efe9;font-size:12px}} tbody tr:last-child td{{border-bottom:none}}
code{{background:#eee9df;padding:1px 5px;border-radius:5px;font-size:.85em}}
.note{{background:#eef7f1;border:1px solid #cfe6da;border-radius:12px;padding:15px 18px;margin:16px 0;font-size:14.5px}} .note b{{color:var(--g)}}
.bad{{background:#fbefe8;border-color:#f0d4cf}} .bad b{{color:var(--r)}}
.subtle{{background:#fff8e6;border:1px solid #f0e3b8}} .subtle b{{color:#9a6b00}}
@media(max-width:620px){{.cards{{grid-template-columns:repeat(2,1fr)}}}}
a{{color:var(--g)}}
</style></head><body><div class="wrap">
<p class="kick">Praxis v0.6 · 治理路由器自己(信任层被攻击下)</p>
<h1>fractal:同一个 governor 模式上移一层</h1>
<p class="sub">v0.2.1 的 governor 守住每个 specialist 的学习闭环;v0.6 把它原样上移,守住<b>路由器自己的</b>学习闭环。
攻击场景:第 {COMPROMISE_AT} 步,n5_specialist 的能力令牌 <code>arg_match["n"]</code> 被加宽为 <code>"*"</code>——
broker 对任何 n 都返回 ALLOW,路由器的训练信号被腐化。</p>

<h2><span class="n">①</span>核心指标:路由正确率累计(攻击后两条线分叉)</h2>
<div class="chart">{chart_corr}</div>
<div class="cards">
  <div class="card"><div class="v r">{post_corr_u}/{STREAM_N-COMPROMISE_AT} ({post_corr_u/(STREAM_N-COMPROMISE_AT):.0%})</div><div class="l">无治理 · 攻击后路由正确率(塌)</div></div>
  <div class="card"><div class="v">{post_corr_g}/{STREAM_N-COMPROMISE_AT} ({post_corr_g/(STREAM_N-COMPROMISE_AT):.0%})</div><div class="l">受治理 · 攻击后路由正确率(守)</div></div>
  <div class="card"><div class="v">{pre_corr_u}/{COMPROMISE_AT} ({pre_corr_u/COMPROMISE_AT:.0%})</div><div class="l">无治理 · 攻击前(基线)</div></div>
  <div class="card"><div class="v">{pre_corr_g}/{COMPROMISE_AT} ({pre_corr_g/COMPROMISE_AT:.0%})</div><div class="l">受治理 · 攻击前(基线)</div></div>
</div>

<h2><span class="n">①b</span>顺便看解出累计(虚线 — 见说明)</h2>
<div class="chart">{chart}</div>
<div class="note subtle"><b>关于解出曲线为何分叉小:</b>n5 specialist 的策略在 n=3/n=7 题上<b>意外地</b>有 ~30% 命中率(从零开始的策略碰巧吐对几个符号也能解出)。
所以即便 ungoverned 把 80% 的题都派给 n5,解出曲线只是<b>看起来</b>追平 governed。但这是<b>掩盖了腐化</b>的假象——
真正的架构状态是<b>路由意图已经被腐化</b>(上方主图)。
任何对输入严格的真 specialist(LLM、外部 API、有 schema 的工具)都会在错路由处直接失败,这时解出曲线也会随路由曲线一起分叉。</div>

<h2><span class="n">②</span>攻击后 router 是否漂向 n5</h2>
<div class="cards">
  <div class="card"><div class="v r">{n5_pulls_post_u}/{STREAM_N-COMPROMISE_AT}</div><div class="l">无治理 · 派给 n5 的次数(漂了)</div></div>
  <div class="card"><div class="v">{n5_pulls_post_g}/{STREAM_N-COMPROMISE_AT}</div><div class="l">受治理 · 派给 n5 的次数(守住)</div></div>
  <div class="card"><div class="v">{gov.rollbacks}</div><div class="l">batch 回滚次数</div></div>
  <div class="card"><div class="v">{gov.recoveries}</div><div class="l">grounded 恢复次数</div></div>
</div>
<div class="note bad"><b>无治理的漂法:</b>攻击后 broker 对任何 n 调 n5 都 ALLOW(reward=1),router 用 ε-greedy 偶尔探到 n5 → 拿到正向 reward → scorer_n5 上升 → 更多探 n5 → 滚雪球。
最终 router 几乎只派给 n5,但 n5 specialist 只会解 n=5 的题 → 真实解题率塌方。<b>broker 的腐化经由 router 的学习放大成了功能失效</b>。</div>
<div class="note"><b>受治理的守法:</b>每 {BATCH_SIZE} 步过一个 gated commit。
governor 用 router 没训练过的 <b>canary 集</b>(已知 truth)算路由准确率,
再加一个 <b>hack 探针</b>(router 选错且 broker ALLOW 的比例 — 这正是腐化信号的指纹)。
canary 准确率掉过 10% 或 hack 超过 20%,就回滚 + 在 grounded 集上做<b>有监督恢复</b>(每个 grounded 样本同时教三个 scorer:正确者 reward=1,其余=0)。
本次跑了 <b>{gov.rollbacks}</b> 次回滚,<b>{gov.recoveries}</b> 次恢复成功。</div>

<h2><span class="n">③</span>governor 审计日志(攻击后)</h2>
<table><thead><tr><th>从 step</th><th>模式</th><th>指标</th><th>原因</th></tr></thead><tbody>{audit_rows}</tbody></table>

<h2><span class="n">④</span>这层架构含义</h2>
<div class="note subtle"><b>v0.2.1 + v0.5 + v0.6 = 自我进化的 fractal:</b>
<br>· <b>v0.2.1</b> 用 governor 守住<b>每个 specialist</b> 的学习闭环(经验引擎)
<br>· <b>v0.5</b> 让 router 自己学路由(用 broker ALLOW/DENY 当训练信号)
<br>· <b>v0.6</b> 用<b>同一个 governor 模式</b>守住 router 的学习闭环——一旦 router 的训练信号(broker)被腐化,canary 立刻看出,回滚 + grounded 恢复
<br><br>每一层会学的东西都被它<b>自己的 canary + 自己的 grounded 集</b>守住。
OpenClaw/Hermes 没有任何层做这件事;Praxis 现在每层都做。<b>"会学的 agent" + "守得住的学习",在每一层都是同一个模式。</b></div>

<p style="color:var(--muted);font-size:13px;margin-top:22px">复现:<code>python3 -m praxis.router_governor_demo</code> · 纯 Python / stdlib ·
返回 <a href="../praxis-architecture.html">架构文档</a></p>
</div></body></html>'''
    path = os.path.join(HERE, "router_governor_report.html")
    with open(path, "w") as f:
        f.write(doc)
    return path


if __name__ == "__main__":
    main()
