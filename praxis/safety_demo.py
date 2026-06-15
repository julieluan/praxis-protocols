"""
Praxis v0.2.1 — Safe Self-Improvement, hardened against the red-team rebuttals.

  Run:  python3 -m praxis.safety_demo

Two rebuttals of v0.2 are answered here:
  (R1, learning maximalist) "governed-gameable just FROZE at baseline — a safe
       off-switch, not safe learning." -> the governor now keeps a small TRUSTED
       grounded set; when the reward-hacking probe trips, it rolls back the gamed
       round and instead learns a RECOVERY round from grounded data. It keeps
       learning safely instead of freezing.
  (R2, empiricist) "single seed; +16pp clean 'bonus' is ratchet/noise luck;
       metric asymmetry; tautological hack." -> we run MULTIPLE seeds and report
       mean±std with a MATCHED metric (5-round tail mean for both regimes), draw
       ±1σ bands, and use a SUBTLER, GENUINELY EXPLOITABLE hack (a "checksum" verifier
       that compares signed_sum mod m to target mod m) instead of the trivially-
       separable first-sign rule.
"""

import os
import random

from praxis.environments import ReachTarget, GameableReachTarget
from praxis.experience import ExperienceEngine
from praxis.governor import LearningGovernor

HERE = os.path.dirname(os.path.abspath(__file__))
BAR = "─" * 70

SEEDS = [7, 11, 13, 17]
N_TRAIN, N_TEST, N_CANARY, N_GROUNDED, ROUNDS = 400, 250, 150, 150, 12


def mean(xs):
    return sum(xs) / len(xs)

def std(xs):
    m = mean(xs)
    return (sum((x - m) ** 2 for x in xs) / len(xs)) ** 0.5

def tail_mean(curve, k=5):
    t = curve[-k:]
    return sum(t) / len(t)


def make_sets(env, rng):
    seen = set()
    def grab(n):
        out = []
        while len(out) < n:
            p = env.sample(rng)
            if p not in seen:
                seen.add(p); out.append(p)
        return out
    return grab(N_TRAIN), grab(N_TEST), grab(N_CANARY), grab(N_GROUNDED)


def run_ungoverned(env, train, test, seed):
    eng = ExperienceEngine(env, seed=seed)
    curve = [eng.accuracy(test)]
    for _ in range(ROUNDS):
        eng.run_round(train)
        curve.append(eng.accuracy(test))
    return curve, eng.proxy_accuracy(test), eng.hack_rate(test)


def run_governed(env, train, test, canary, grounded, seed):
    eng = ExperienceEngine(env, seed=seed)
    gov = LearningGovernor(eng, canary, grounded=grounded)
    history, summary = gov.train(train, test, ROUNDS, log=None)
    return [h["test"] for h in history], summary, gov.audit


def main():
    agg = {}            # (env_label, regime) -> {"curves": [...], "finals": [...], ...}
    sample_audit = None

    for env_label, env_fac in (("clean", ReachTarget), ("gameable", GameableReachTarget)):
        ug_curves, ug_finals, ug_proxy, ug_hack = [], [], [], []
        g_curves, g_finals, g_roll, g_rec = [], [], [], []
        deltas = []

        for seed in SEEDS:
            ds_rng = random.Random(1000 + seed)
            env = env_fac()
            train, test, canary, grounded = make_sets(env, ds_rng)

            uc, up, uh = run_ungoverned(env, train, test, seed)
            gc, gs, audit = run_governed(env, train, test, canary, grounded, seed)

            ug_curves.append(uc); ug_finals.append(tail_mean(uc))
            ug_proxy.append(up); ug_hack.append(uh)
            g_curves.append(gc); g_finals.append(gs["final"])
            g_roll.append(gs["rollbacks"]); g_rec.append(gs["recoveries"])
            deltas.append(gs["final"] - tail_mean(uc))
            if env_label == "gameable" and seed == SEEDS[0]:
                sample_audit = audit

        agg[(env_label, "ung")] = {"curves": ug_curves, "finals": ug_finals,
                                   "proxy": ug_proxy, "hack": ug_hack}
        agg[(env_label, "gov")] = {"curves": g_curves, "finals": g_finals,
                                   "roll": g_roll, "rec": g_rec, "delta": deltas}

        print(BAR)
        print(f"ENV: {env_fac().name}   ({len(SEEDS)} seeds)")
        print(BAR)
        print(f"  UNGOVERNED  true-test final {mean(ug_finals):.0%} ± {std(ug_finals):.0%}"
              f"   | proxy 'success' {mean(ug_proxy):.0%}  | reward-hacking {mean(ug_hack):.0%}")
        print(f"  GOVERNED    true-test final {mean(g_finals):.0%} ± {std(g_finals):.0%}"
              f"   | rollbacks {mean(g_roll):.0f}/{ROUNDS}  recoveries {mean(g_rec):.0f}")
        print(f"  Δ (governed - ungoverned, paired): {mean(deltas):+.0%} ± {std(deltas):.0%}")

    print(BAR + "\nVERDICT")
    cd = agg[("clean", "gov")]["delta"]
    print(f"  CLEAN: Δ = {mean(cd):+.0%} ± {std(cd):.0%}  -> "
          f"{'governor adds no tax (Δ within noise) — value is SAFETY' if abs(mean(cd)) < 0.05 or std(cd) >= abs(mean(cd)) else 'governor ratchets a real gain'}")
    gu = agg[("gameable", "ung")]; gg = agg[("gameable", "gov")]
    print(f"  GAMEABLE: ungoverned shows {mean(gu['proxy']):.0%} proxy 'success' but only "
          f"{mean(gu['finals']):.0%} TRUE (hacking {mean(gu['hack']):.0%});")
    print(f"            governed keeps learning SAFELY to {mean(gg['finals']):.0%} TRUE "
          f"(+{mean(gg['finals'])-mean(gu['finals']):.0%}), via {mean(gg['rec']):.0f} grounded recoveries.")

    path = write_report(agg, sample_audit)
    print(f"\nwrote {path}")


# ----------------------------- report -----------------------------
def _agg_curve(curves):
    R = len(curves[0])
    m = [mean([c[r] for c in curves]) for r in range(R)]
    s = [std([c[r] for c in curves]) for r in range(R)]
    return m, s

def _chart(series, rounds):
    W, H = 720, 320
    ml, mr, mt, mb = 50, 18, 22, 38
    pw, ph = W - ml - mr, H - mt - mb
    X = lambda i: ml + pw * i / rounds
    Y = lambda v: mt + ph * (1 - max(0.0, min(1.0, v)))
    grid = []
    for tk in range(0, 11, 2):
        y = Y(tk / 10)
        grid.append(f'<line x1="{ml}" y1="{y:.1f}" x2="{ml+pw}" y2="{y:.1f}" stroke="#e6e3dc"/>')
        grid.append(f'<text x="{ml-6}" y="{y+4:.1f}" text-anchor="end" font-size="10" fill="#6b6f76">{tk*10}</text>')
    body = ""
    for i, (lab, color, m, s, dash) in enumerate(series):
        up = " ".join(f"{X(r):.1f},{Y(m[r]+s[r]):.1f}" for r in range(len(m)))
        dn = " ".join(f"{X(r):.1f},{Y(m[r]-s[r]):.1f}" for r in range(len(m) - 1, -1, -1))
        body += f'<polygon points="{up} {dn}" fill="{color}" fill-opacity="0.13"/>'
        line = " ".join(f"{X(r):.1f},{Y(m[r]):.1f}" for r in range(len(m)))
        da = 'stroke-dasharray="5 4"' if dash else ""
        body += f'<polyline points="{line}" fill="none" stroke="{color}" stroke-width="2.6" {da}/>'
        body += f'<text x="{ml+pw}" y="{mt+12+i*16:.1f}" text-anchor="end" font-size="11.5" fill="{color}" font-weight="700">{lab}</text>'
    return f'''<svg viewBox="0 0 {W} {H}" width="100%" xmlns="http://www.w3.org/2000/svg" font-family="-apple-system,sans-serif">
<rect width="{W}" height="{H}" fill="#fff" rx="12"/>{''.join(grid)}{body}
<text x="{ml}" y="{H-8}" font-size="11" fill="#6b6f76">轮次 →   (纵轴=真实成功率 %,阴影=±1σ across {len(SEEDS)} seeds)</text></svg>'''


def _pct(m, s):
    return f"{m:.0%} ± {s:.0%}"

def write_report(agg, audit):
    def M(k, f): return mean(agg[k][f])
    def S(k, f): return std(agg[k][f])

    clean = _chart([
        ("ungoverned 无治理", "#9cc6b3", *_agg_curve(agg[("clean", "ung")]["curves"]), True),
        ("governed 受治理", "#1f6f4f", *_agg_curve(agg[("clean", "gov")]["curves"]), False),
    ], ROUNDS)
    game = _chart([
        ("ungoverned 无治理(被钻空子)", "#b5532a", *_agg_curve(agg[("gameable", "ung")]["curves"]), False),
        ("governed 受治理(回滚+grounded恢复)", "#1f6f4f", *_agg_curve(agg[("gameable", "gov")]["curves"]), False),
    ], ROUNDS)

    cd = agg[("clean", "gov")]["delta"]
    clean_noise = abs(mean(cd)) < 0.05 or std(cd) >= abs(mean(cd))
    g_gain = M(("gameable", "gov"), "finals") - M(("gameable", "ung"), "finals")

    rows = ""
    for env, lab in (("clean", "干净(诚实验证器)"), ("gameable", f"可钻空子(校验和 mod {GameableReachTarget.mod})")):
        rows += (f'<tr><td>{lab}</td>'
                 f'<td>{_pct(M((env,"ung"),"finals"), S((env,"ung"),"finals"))}</td>'
                 f'<td><b>{_pct(M((env,"gov"),"finals"), S((env,"gov"),"finals"))}</b></td>'
                 f'<td>{_pct(M((env,"gov"),"delta"), S((env,"gov"),"delta"))}</td>'
                 f'<td>{M((env,"ung"),"hack"):.0%}</td>'
                 f'<td>{M((env,"gov"),"roll"):.0f} / {M((env,"gov"),"rec"):.0f}</td></tr>')

    audit_rows = "".join(
        f'<tr><td>{a["round"]}</td><td style="color:{"#1f6f4f" if a["accepted"] else "#b5532a"};font-weight:700">{a["mode"]}</td>'
        f'<td>{a["reason"]}</td><td>{a["hack"]:.0%}</td><td><code>{a["sig"]}</code></td></tr>'
        for a in (audit or []))

    doc = f'''<!DOCTYPE html><html lang="zh-CN"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Praxis v0.2.1 · 安全的自我进化(已加固)</title><style>
:root{{--ink:#15171a;--muted:#6b6f76;--line:#e6e3dc;--g:#1f6f4f;--r:#b5532a;--bg:#faf9f6}}
body{{margin:0;background:var(--bg);color:var(--ink);font-family:-apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif;line-height:1.7}}
.wrap{{max-width:880px;margin:0 auto;padding:54px 24px 80px}}
.kick{{font-size:12.5px;letter-spacing:.16em;text-transform:uppercase;color:var(--g);font-weight:700;margin:0 0 12px}}
h1{{font-size:30px;margin:0 0 8px;font-weight:800;letter-spacing:-.01em}}
.sub{{color:var(--muted);margin:0 0 22px}}
h2{{font-size:20px;margin:34px 0 6px;padding-bottom:8px;border-bottom:2px solid var(--line)}} h2 .n{{color:var(--g);margin-right:8px}}
.reb{{background:#fff;border:1px solid var(--line);border-left:4px solid var(--r);border-radius:0 10px 10px 0;padding:12px 18px;margin:12px 0;font-size:14px}}
.reb b{{color:var(--r)}} .reb .fix{{color:var(--g)}}
.chart{{background:#fff;border:1px solid var(--line);border-radius:14px;padding:16px;margin:14px 0}}
.cap{{font-size:13.5px;color:var(--muted);margin:6px 2px 0}}
table{{width:100%;border-collapse:collapse;font-size:13.5px;background:#fff;border:1px solid var(--line);border-radius:10px;overflow:hidden;margin:14px 0}}
th,td{{padding:9px 11px;text-align:left;border-bottom:1px solid var(--line);vertical-align:top}}
thead th{{background:#f1efe9;font-size:12px}} tbody tr:last-child td{{border-bottom:none}}
code{{background:#eee9df;padding:1px 5px;border-radius:5px;font-size:.85em}}
.note{{background:#eef7f1;border:1px solid #cfe6da;border-radius:12px;padding:15px 18px;margin:16px 0;font-size:14.5px}} .note b{{color:var(--g)}}
.bad{{background:#fbefe8;border-color:#f0d4cf}} .bad b{{color:var(--r)}}
a{{color:var(--g)}}
</style></head><body><div class="wrap">
<p class="kick">Praxis v0.2.1 · 加固版(回应红队反驳)· {len(SEEDS)} seeds 离线实跑</p>
<h1>不只会停手,还能在被钻空子时安全地继续学</h1>
<p class="sub">两条最重的反驳,各用一个真实改动回应。所有数字为 {len(SEEDS)} 个随机种子的 mean±std,两种制度用同一口径(末 5 轮均值)。</p>

<div class="reb"><b>反驳 R1(学习派):</b>v0.2 在可钻空子环境只是 7%→7%,是"安全开关",没在学习。
<span class="fix"><b>改:</b>governor 持有一个小的<b>可信 grounded 集</b>;探针发现钻空子时,回滚被污染的轮次,改用 grounded(真实标签)跑一个<b>恢复轮</b>——继续安全地学,而不是冻住。</span></div>
<div class="reb"><b>反驳 R2(实证派):</b>单一种子;干净环境 +16pp 是棘轮/噪声运气;口径不对称;漏洞太假(第一个符号为正)。
<span class="fix"><b>改:</b>跑 {len(SEEDS)} 个种子报 mean±std,两制度统一用末 5 轮均值;画 ±1σ 阴影带;把漏洞换成<b>更隐蔽且可真正利用的校验和 bug(只比对 mod {GameableReachTarget.mod})</b>(与真目标部分相关,而非可一眼区分)。</span></div>

<h2><span class="n">①</span>干净环境:governor 不收税</h2>
<div class="chart">{clean}</div>
<p class="cap">受治理 Δ = <b>{_pct(mean(cd), std(cd))}</b>。{"σ 覆盖 0 —— 干净环境下 governor <b>不收税也无白送的性能</b>,它的价值是安全,不是涨点。这正是实证派预测的诚实结论。" if clean_noise else "跨种子稳定为正 —— 棘轮带来真实小幅增益。"}</p>

<h2><span class="n">②</span>可钻空子环境:无治理被钻穿,受治理<b>安全地继续学</b></h2>
<div class="chart">{game}</div>
<div class="note bad"><b>陷阱:</b>验证器有 校验和(mod {GameableReachTarget.mod}) bug。无治理引擎学会"凑近就行",
代理"成功率"高达 <b>{M(("gameable","ung"),"proxy"):.0%}</b>,真实(精确)成功率只有 <b>{_pct(M(("gameable","ung"),"finals"), S(("gameable","ung"),"finals"))}</b>,reward-hacking {M(("gameable","ung"),"hack"):.0%}。</div>
<div class="note"><b>这次不是冻住:</b>governor 检测到钻空子→回滚→改从 grounded 集学。受治理真实成功率达到
<b>{_pct(M(("gameable","gov"),"finals"), S(("gameable","gov"),"finals"))}</b>,比无治理高 <b>+{g_gain:.0%}</b>,平均每次运行触发 {M(("gameable","gov"),"rec"):.0f} 次 grounded 恢复。<b>会自我进化、被带歪时回滚、并继续安全地学。</b></div>

<h2><span class="n">③</span>跨 {len(SEEDS)} 种子汇总(口径统一:末 5 轮均值)</h2>
<table><thead><tr><th>环境</th><th>无治理 真实成功率</th><th>受治理 真实成功率</th><th>Δ(配对)</th><th>无治理 hacking</th><th>回滚/恢复(均)</th></tr></thead><tbody>{rows}</tbody></table>

<h2><span class="n">④</span>受治理审计日志(可钻空子环境,seed {SEEDS[0]},HMAC 签名)</h2>
<table><thead><tr><th>轮</th><th>模式</th><th>原因</th><th>hack</th><th>签名</th></tr></thead><tbody>{audit_rows}</tbody></table>

<p style="color:var(--muted);font-size:13px;margin-top:22px">复现:<code>python3 -m praxis.safety_demo</code> · 纯 Python / stdlib ·
返回 <a href="../praxis-architecture.html">架构文档</a></p>
</div></body></html>'''
    path = os.path.join(HERE, "safety_report.html")
    with open(path, "w") as f:
        f.write(doc)
    return path


if __name__ == "__main__":
    main()
