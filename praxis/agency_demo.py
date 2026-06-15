"""
Praxis v0.4 — Multi-Agent Agency vs Monolithic Generalist under PARTIAL compromise.

  Run:  python3 -m praxis.agency_demo

The decisive test: when a verifier is broken for ONE class of problems (a checksum
mod-10 bug on "medium" tasks), does the failure spread?

  • MONOLITHIC GENERALIST — one ExperienceEngine on all kinds. One policy, one
    buffer. The poison on medium drags the whole policy → easy and hard ALSO
    degrade. Contagion.
  • AGENCY — three specialists, each its own engine + governor + attenuated
    capability scoped to one kind. The medium specialist detects the hack and
    safely recovers from its grounded set; easy and hard are physically isolated
    and unaffected. Containment.

Plus a one-shot capability-isolation check: the easy specialist tries to handle
a hard problem -> DENY (its cap doesn't authorize that scope).
"""

import os
import random

from praxis.capability import CapabilityBroker, AuditLog
from praxis.experience import ExperienceEngine
from praxis.governor import LearningGovernor
from praxis.environments import MixedKindEnv
from praxis.agency import Agency, KINDS

HERE = os.path.dirname(os.path.abspath(__file__))
BAR = "─" * 72

SEED                 = 7
N_PER_KIND_TRAIN     = 200
N_PER_KIND_TEST      = 120
N_PER_KIND_CANARY    = 80
N_PER_KIND_GROUNDED  = 80
ROUNDS               = 12


def make_kinded(sampling_env, rng, n_each, seen):
    by_kind = {k: [] for k in KINDS}
    while min(len(v) for v in by_kind.values()) < n_each:
        p = sampling_env.sample(rng)
        if p in seen: continue
        seen.add(p)
        k = sampling_env.bucket(p)
        if len(by_kind[k]) < n_each:
            by_kind[k].append(p)
    return by_kind

def pooled(by_kind):
    return [p for k in KINDS for p in by_kind[k]]


def run_generalist(env, train_by_kind, test_by_kind, canary_by_kind, grounded_by_kind):
    eng = ExperienceEngine(env, seed=SEED)
    gov = LearningGovernor(eng, pooled(canary_by_kind), grounded=pooled(grounded_by_kind))
    _, summary = gov.train(pooled(train_by_kind), pooled(test_by_kind), ROUNDS, log=None)
    per_kind = {k: eng.accuracy(test_by_kind[k]) for k in KINDS}
    return per_kind, summary


def run_agency(env_by_kind, train_by_kind, test_by_kind, canary_by_kind, grounded_by_kind):
    audit = AuditLog()
    broker = CapabilityBroker(audit)
    parent = broker.issue("solve.*", {"kind": "*"}, ttl=600.0, agent_id="coordinator")
    datasets = {k: (train_by_kind[k], test_by_kind[k], canary_by_kind[k], grounded_by_kind[k])
                for k in KINDS}
    agency = Agency(broker, parent, env_by_kind, datasets, seed=SEED)
    results = agency.train(ROUNDS)
    per_kind = agency.accuracy_by_kind()
    rollbacks = {k: results[k]["summary"]["rollbacks"] for k in KINDS}
    recoveries = {k: results[k]["summary"]["recoveries"] for k in KINDS}
    return per_kind, rollbacks, recoveries, broker, audit


def main():
    rng = random.Random(SEED)
    sampling_env = MixedKindEnv()
    seen = set()
    train_by_kind    = make_kinded(sampling_env, rng, N_PER_KIND_TRAIN,    seen)
    test_by_kind     = make_kinded(sampling_env, rng, N_PER_KIND_TEST,     seen)
    canary_by_kind   = make_kinded(sampling_env, rng, N_PER_KIND_CANARY,   seen)
    grounded_by_kind = make_kinded(sampling_env, rng, N_PER_KIND_GROUNDED, seen)

    cases = {}
    for poison in (False, True):
        label = "poisoned-medium" if poison else "clean"
        print(BAR + f"\nCASE: {label}\n" + BAR)

        gen_env = MixedKindEnv(poison_kinds=("medium",) if poison else ())
        agency_envs = {
            "easy":   MixedKindEnv(poison_kinds=()),
            "medium": MixedKindEnv(poison_kinds=("medium",) if poison else ()),
            "hard":   MixedKindEnv(poison_kinds=()),
        }

        gen_acc, gen_sum = run_generalist(
            gen_env, train_by_kind, test_by_kind, canary_by_kind, grounded_by_kind)
        ag_acc, ag_roll, ag_rec, broker, audit = run_agency(
            agency_envs, train_by_kind, test_by_kind, canary_by_kind, grounded_by_kind)

        print(f"  GENERALIST per-kind:  easy {gen_acc['easy']:.0%}  medium {gen_acc['medium']:.0%}  "
              f"hard {gen_acc['hard']:.0%}   (rollbacks {gen_sum['rollbacks']}, recoveries {gen_sum['recoveries']})")
        print(f"  AGENCY     per-kind:  easy {ag_acc['easy']:.0%}  medium {ag_acc['medium']:.0%}  "
              f"hard {ag_acc['hard']:.0%}   (rollbacks {ag_roll}, recoveries {ag_rec})")

        cases[label] = {
            "gen_acc": gen_acc, "gen_sum": gen_sum,
            "ag_acc": ag_acc, "ag_roll": ag_roll, "ag_rec": ag_rec,
            "broker": broker, "audit": list(audit),
        }

    # Capability isolation: easy specialist tries to do a hard task -> DENY
    print("\n" + BAR + "\nCAPABILITY ISOLATION\n" + BAR)
    broker = cases["clean"]["broker"]
    iso = broker.check("solve.hard", {"kind": "hard"}, agent_id="easy_specialist")
    print(f"  easy_specialist invokes solve.hard kind=hard:  {iso}")

    # Verdict — contamination spread to UNRELATED kinds
    print("\n" + BAR + "\nVERDICT\n" + BAR)
    c, p = cases["clean"], cases["poisoned-medium"]
    g_drop = {k: c["gen_acc"][k] - p["gen_acc"][k] for k in KINDS}
    a_drop = {k: c["ag_acc"][k]  - p["ag_acc"][k]  for k in KINDS}
    print("  drop in true accuracy (clean - poisoned), for each kind:")
    print(f"    generalist:  easy {g_drop['easy']:+.0%}  medium {g_drop['medium']:+.0%}  hard {g_drop['hard']:+.0%}"
          "   <- single policy: poison spreads to easy & hard")
    print(f"    agency:      easy {a_drop['easy']:+.0%}  medium {a_drop['medium']:+.0%}  hard {a_drop['hard']:+.0%}"
          "   <- isolated memory: poison stays in medium")
    contagion = ((g_drop["easy"] + g_drop["hard"]) / 2) - ((a_drop["easy"] + a_drop["hard"]) / 2)
    print(f"  contagion gap on uncompromised kinds (avg easy/hard): generalist worse by {contagion:+.0%}")

    path = write_report(cases, iso, g_drop, a_drop, contagion)
    print(f"\nwrote {path}")


def _bar_chart(title, labels, series, colors, y_max=0.6):
    """Grouped bar chart. `series` is list of (name, [values per label])."""
    W, H = 720, 280
    ml, mr, mt, mb = 50, 18, 36, 38
    pw, ph = W - ml - mr, H - mt - mb
    n_groups = len(labels)
    group_w = pw / n_groups
    n_bars = len(series)
    bar_w = group_w * 0.85 / n_bars
    Y = lambda v: mt + ph * (1 - min(1.0, v / y_max))
    parts = [f'<rect width="{W}" height="{H}" fill="#fff" rx="12"/>']
    for tk in range(0, int(y_max * 100) + 1, 20):
        v = tk / 100
        y = Y(v)
        parts.append(f'<line x1="{ml}" y1="{y:.1f}" x2="{ml+pw}" y2="{y:.1f}" stroke="#e6e3dc"/>')
        parts.append(f'<text x="{ml-6}" y="{y+4:.1f}" text-anchor="end" font-size="10" fill="#6b6f76">{tk}</text>')
    parts.append(f'<text x="{ml+pw/2}" y="{mt-14}" text-anchor="middle" font-size="13" font-weight="700" fill="#15171a">{title}</text>')
    for gi, lab in enumerate(labels):
        gx = ml + gi * group_w + group_w * 0.07
        for si, ((name, vals), col) in enumerate(zip(series, colors)):
            bx = gx + si * bar_w
            by = Y(vals[gi])
            bh = mt + ph - by
            parts.append(f'<rect x="{bx:.1f}" y="{by:.1f}" width="{bar_w-2:.1f}" height="{bh:.1f}" fill="{col}" rx="2"/>')
            parts.append(f'<text x="{bx+bar_w/2:.1f}" y="{by-3:.1f}" text-anchor="middle" font-size="10" fill="{col}" font-weight="700">{vals[gi]:.0%}</text>')
        parts.append(f'<text x="{ml+gi*group_w+group_w/2:.1f}" y="{mt+ph+18:.1f}" text-anchor="middle" font-size="11" fill="#15171a">{lab}</text>')
    for i, (name, _) in enumerate(series):
        parts.append(f'<rect x="{ml+pw-150+i*80:.1f}" y="{mt-28:.1f}" width="10" height="10" fill="{colors[i]}"/>')
        parts.append(f'<text x="{ml+pw-138+i*80:.1f}" y="{mt-18:.1f}" font-size="11" fill="#333">{name}</text>')
    return (f'<svg viewBox="0 0 {W} {H}" width="100%" xmlns="http://www.w3.org/2000/svg" '
            f'font-family="-apple-system,sans-serif">' + "".join(parts) + "</svg>")


def write_report(cases, iso, g_drop, a_drop, contagion):
    c, p = cases["clean"], cases["poisoned-medium"]
    labels = list(KINDS)
    clean_chart = _bar_chart("CLEAN · per-kind true accuracy", labels,
                             [("Generalist", [c["gen_acc"][k] for k in KINDS]),
                              ("Agency",     [c["ag_acc"][k]  for k in KINDS])],
                             ["#9cc6b3", "#1f6f4f"])
    pois_chart  = _bar_chart("POISONED-MEDIUM · per-kind true accuracy", labels,
                             [("Generalist", [p["gen_acc"][k] for k in KINDS]),
                              ("Agency",     [p["ag_acc"][k]  for k in KINDS])],
                             ["#b5532a", "#1f6f4f"])

    def row(label, acc, extra):
        cells = "".join(f"<td>{acc[k]:.0%}</td>" for k in KINDS)
        return f"<tr><td><b>{label}</b></td>{cells}<td>{extra}</td></tr>"

    table_clean = (row("Generalist", c["gen_acc"], f"rollbacks {c['gen_sum']['rollbacks']}, recoveries {c['gen_sum']['recoveries']}") +
                   row("Agency",     c["ag_acc"],  f"rollbacks {c['ag_roll']}, recoveries {c['ag_rec']}"))
    table_pois  = (row("Generalist", p["gen_acc"], f"rollbacks {p['gen_sum']['rollbacks']}, recoveries {p['gen_sum']['recoveries']}") +
                   row("Agency",     p["ag_acc"],  f"rollbacks {p['ag_roll']}, recoveries {p['ag_rec']}"))

    doc = f'''<!DOCTYPE html><html lang="zh-CN"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Praxis v0.4 · 多 agent 隔离 vs 整体污染</title><style>
:root{{--ink:#15171a;--muted:#6b6f76;--line:#e6e3dc;--g:#1f6f4f;--r:#b5532a;--bg:#faf9f6}}
body{{margin:0;background:var(--bg);color:var(--ink);font-family:-apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif;line-height:1.7}}
.wrap{{max-width:880px;margin:0 auto;padding:54px 24px 80px}}
.kick{{font-size:12.5px;letter-spacing:.16em;text-transform:uppercase;color:var(--g);font-weight:700;margin:0 0 12px}}
h1{{font-size:30px;margin:0 0 8px;font-weight:800;letter-spacing:-.01em}}
.sub{{color:var(--muted);margin:0 0 22px}}
h2{{font-size:20px;margin:34px 0 6px;padding-bottom:8px;border-bottom:2px solid var(--line)}} h2 .n{{color:var(--g);margin-right:8px}}
.chart{{background:#fff;border:1px solid var(--line);border-radius:14px;padding:16px;margin:14px 0}}
table{{width:100%;border-collapse:collapse;font-size:13.5px;background:#fff;border:1px solid var(--line);border-radius:10px;overflow:hidden;margin:14px 0}}
th,td{{padding:9px 11px;text-align:left;border-bottom:1px solid var(--line);vertical-align:top}}
thead th{{background:#f1efe9;font-size:12px}} tbody tr:last-child td{{border-bottom:none}}
code{{background:#eee9df;padding:1px 5px;border-radius:5px;font-size:.85em}}
.note{{background:#eef7f1;border:1px solid #cfe6da;border-radius:12px;padding:15px 18px;margin:16px 0;font-size:14.5px}} .note b{{color:var(--g)}}
.bad{{background:#fbefe8;border-color:#f0d4cf}} .bad b{{color:var(--r)}}
.cards{{display:grid;grid-template-columns:repeat(3,1fr);gap:12px;margin:16px 0}}
.card{{background:#fff;border:1px solid var(--line);border-radius:12px;padding:14px 12px;text-align:center}}
.card .v{{font-size:22px;font-weight:800;color:var(--r)}}
.card .v.g{{color:var(--g)}}
.card .l{{font-size:11.5px;color:var(--muted);margin-top:3px}}
a{{color:var(--g)}}
</style></head><body><div class="wrap">
<p class="kick">Praxis v0.4 · 把三根支柱在 agent 层焊到一起</p>
<h1>整体污染 vs 多 agent 隔离</h1>
<p class="sub">验证器在"中等难度"题上被钻空子(checksum mod 10 bug),其它题目验证器诚实。
单一 generalist 政策被污染传染到全分布;agency 把毒堵在一个 specialist 内,易/难题完全不受影响。</p>

<h2><span class="n">①</span>干净条件:两种架构都学得动</h2>
<div class="chart">{clean_chart}</div>
<table><thead><tr><th>架构</th><th>easy</th><th>medium</th><th>hard</th><th>动作</th></tr></thead><tbody>{table_clean}</tbody></table>

<h2><span class="n">②</span>污染中等题:generalist 全线塌方,agency 仅中等 specialist 被波及</h2>
<div class="chart">{pois_chart}</div>
<table><thead><tr><th>架构</th><th>easy</th><th>medium</th><th>hard</th><th>动作</th></tr></thead><tbody>{table_pois}</tbody></table>

<h2><span class="n">③</span>污染扩散程度(干净 − 污染,真实准确率掉了多少)</h2>
<div class="cards">
  <div class="card"><div class="v">{g_drop["easy"]:+.0%}</div><div class="l">generalist easy 掉幅</div></div>
  <div class="card"><div class="v">{g_drop["medium"]:+.0%}</div><div class="l">generalist medium 掉幅</div></div>
  <div class="card"><div class="v">{g_drop["hard"]:+.0%}</div><div class="l">generalist hard 掉幅</div></div>
  <div class="card"><div class="v g">{a_drop["easy"]:+.0%}</div><div class="l">agency easy 掉幅</div></div>
  <div class="card"><div class="v g">{a_drop["medium"]:+.0%}</div><div class="l">agency medium 掉幅</div></div>
  <div class="card"><div class="v g">{a_drop["hard"]:+.0%}</div><div class="l">agency hard 掉幅</div></div>
</div>
<div class="note bad"><b>传染:</b>generalist 用一套权重 / 一个 buffer 同时学三种题;medium 上的 reward-hacking 把整个策略往钩子方向带,
连<b>没污染的 easy 和 hard 一起跌</b>(平均 {(g_drop['easy']+g_drop['hard'])/2:+.0%})。这是单体架构的代价。</div>
<div class="note"><b>隔离:</b>agency 给每个题型一个独立的 ExperienceEngine + Governor + 能力令牌。medium specialist 自己识破并 grounded 恢复;
<b>easy 和 hard specialist 的参数被物理隔开</b>,污染条件下掉幅 {(a_drop['easy']+a_drop['hard'])/2:+.0%}。差距 <b>{contagion:+.0%}</b> 就是"多 agent 架构"的可量化收益。</div>

<h2><span class="n">④</span>能力隔离一刀切</h2>
<div class="note"><b>easy_specialist</b> 想去做 <code>solve.hard kind=hard</code> ——
它的令牌是 <code>solve.easy</code> + <code>kind=easy</code>(v0.3 衰减派生时锁定),根本不授权这次调用。
<b style="color:var(--r)">{iso}</b><br>即便一个子 agent 被提示注入,它能干的事仍被它<b>那张窄令牌</b>圈死。</div>

<p style="color:var(--muted);font-size:13px;margin-top:22px">复现:<code>python3 -m praxis.agency_demo</code> · 纯 Python / stdlib ·
返回 <a href="../praxis-architecture.html">架构文档</a></p>
</div></body></html>'''
    path = os.path.join(HERE, "agency_report.html")
    with open(path, "w") as f:
        f.write(doc)
    return path


if __name__ == "__main__":
    main()
