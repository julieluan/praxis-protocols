"""
Praxis v0.12 — QualityMonitor: catch the apprentice drifting.

  Run:  python3 -m praxis.quality_demo

Scenario: a stream of 60 tasks split into two phases.

  Phase A (steps 1–30): "old world" tasks — email / calculate / read.
                        Apprentice gets trained, gets confident, takes over.

  Phase B (steps 31–60): distribution SHIFTS. New patterns appear:
                         "translate / encrypt / archive / convert format".
                         Apprentice's keyword features don't fire correctly,
                         so it confidently picks the WRONG tool.

  The QualityMonitor shadow-validates 20% of apprentice calls against the
  teacher; when agreement drops, it automatically raises the confidence
  threshold so HybridReasoner defers more aggressively. Apprentice gets
  taught on every shadow — and eventually catches up.

Teacher is a deterministic rule-based MockTeacher so the demo runs offline
(no Claude calls). The pattern is what matters; swap MockTeacher for
ClaudeCLIReasoner in production.
"""

import os
import random

from praxis.apprentice import Apprentice
from praxis.reasoner import Reasoner, Plan
from praxis.quality_monitor import QualityMonitor


BAR = "─" * 72
HERE = os.path.dirname(os.path.abspath(__file__))


# ---- MockTeacher — deterministic rules, stands in for real Claude ----------
class MockTeacher(Reasoner):
    """A rule-based teacher used in this offline demo. In production this is
    swapped for ClaudeCLIReasoner without touching anything else."""

    def plan(self, task):
        t = task.lower()
        if any(k in t for k in ("email", "mail", "send", "notify")):
            return Plan("send_mail",  "net.smtp",      {}, "rule: mail keyword")
        if any(k in t for k in ("calculate", "compute", "average", "sum")):
            return Plan("compute",    "cpu.transform", {}, "rule: compute keyword")
        if any(k in t for k in ("read ", "show ", "open ", "display ")):
            return Plan("read_file",  "fs.read",       {}, "rule: read keyword")
        if any(k in t for k in ("write ", "save ", "store ")):
            return Plan("write_file", "fs.write",      {}, "rule: write keyword")
        # Phase B patterns (no keyword overlap with apprentice features)
        if any(k in t for k in ("translate", "encrypt", "archive", "convert", "render")):
            return Plan("compute",    "cpu.transform", {}, "rule: B-phase compute task")
        return Plan("none", "noop", {}, "rule: nothing matched")


# ---- streams ---------------------------------------------------------------
PHASE_A = [
    "email bob@example.com saying review is Friday",
    "calculate 17 * 23",
    "read /tmp/report.txt",
    "send Alice an update on the launch",
    "compute the average of 10 20 30",
    "show me /tmp/notes.md",
    "email carol about lunch",
    "write a status line to /tmp/log",
    "calculate 50 * 4",
    "email dave@example.com about Friday",
    "read /tmp/changes.md",
    "sum the values 8 9 10",
    "send eve a heads-up",
    "save the report to /tmp/weekly.md",
    "average of [1, 2, 3]",
]
PHASE_B = [
    "translate 'hello' to french",
    "encrypt 'secret' with AES",
    "archive last week's logs",
    "convert this CSV to JSON",
    "render the chart as PNG",
    "translate 'goodbye' to spanish",
    "encrypt the file with a passphrase",
    "archive all old data",
    "convert XML to YAML",
    "render the report as PDF",
    "translate the body to german",
    "encrypt all messages",
    "archive emails older than 30 days",
    "convert markdown to html",
    "render an SVG diagram",
]


def main():
    rng = random.Random(7)
    apprentice = Apprentice()
    teacher = MockTeacher()
    monitor = QualityMonitor(
        apprentice, teacher,
        shadow_rate=0.25,
        window=12,
        min_agreement=0.75,
        base_threshold=0.65,
        step_up=0.06,
        step_down=0.02,
        max_threshold=0.95,
    )

    # bootstrap: teach a few examples so apprentice isn't pure random init
    bootstrap = PHASE_A[:6] * 2
    rng.shuffle(bootstrap)
    for task in bootstrap:
        apprentice.update(task, teacher.plan(task).tool)

    print(BAR)
    print("Praxis v0.12 · QualityMonitor (shadow-validate, auto-tighten)")
    print(BAR)
    print(f"bootstrap: pre-taught {len(bootstrap)} examples to the apprentice")
    print(f"          classes_seen = {sorted(apprentice.classes_seen)}, updates={apprentice.n_updates}\n")

    # build the actual stream — A first, then SHIFT to B
    stream_A = (PHASE_A + PHASE_A)[:30]
    stream_B = (PHASE_B + PHASE_B)[:30]
    rng.shuffle(stream_A)
    rng.shuffle(stream_B)
    stream = stream_A + stream_B
    shift_at = len(stream_A)

    agreement_over_time = []
    threshold_over_time = []
    decision_over_time = []      # "apprentice"|"defer"
    shadow_over_time = []
    correct_over_time = []
    cumulative_correct = 0

    for i, task in enumerate(stream, 1):
        pred = monitor.predict(task)
        use_apprentice = monitor.should_use_apprentice(pred)
        truth_tool = teacher.plan(task).tool          # ground truth (for measurement only)
        if use_apprentice:
            chosen_tool = pred["apprentice_tool"]
            decided_by = "apprentice"
        else:
            chosen_tool = truth_tool                   # in real life: defer to teacher
            decided_by = "defer→teacher"
        ok = (chosen_tool == truth_tool)
        cumulative_correct += int(ok)
        agreement_over_time.append(monitor.agreement_rate())
        threshold_over_time.append(monitor.current_threshold)
        decision_over_time.append(decided_by)
        shadow_over_time.append(pred["shadowed"])
        correct_over_time.append(ok)
        if i == shift_at:
            print(f"\n  ── DISTRIBUTION SHIFT at step {shift_at} ──\n")
        tag = ("🔍 SHADOW" if pred["shadowed"] else "        ")
        agreed_tag = "✓" if pred.get("agreed") else ("✗" if pred.get("agreed") is False else " ")
        decided_tag = "🧑‍🎓" if decided_by == "apprentice" else "🤖"
        if i <= 8 or i in {shift_at-2, shift_at-1, shift_at, shift_at+1, shift_at+2,
                           shift_at+5, shift_at+10, shift_at+15, shift_at+20, shift_at+25, len(stream)}:
            print(f"  [{i:2d}] {decided_tag} {chosen_tool:14s} | apr_conf {pred['apprentice_conf']:5.0%} | "
                  f"thr {monitor.current_threshold:4.0%} | agree {monitor.agreement_rate():4.0%} | "
                  f"{tag} {agreed_tag}  ← {task[:48]}")

    print()
    print(BAR)
    r = monitor.report()
    print(f"  shadow calls:       {r['shadow_calls']}/{len(stream)} ({r['shadow_calls']/len(stream):.0%})")
    print(f"  disagreements:      {r['disagreements']} ({r['disagreements']/max(1,r['shadow_calls']):.0%} of shadows)")
    print(f"  final agreement:    {r['agreement_rate']:.0%}")
    print(f"  threshold start→now: {monitor.base_threshold:.0%}{r['current_threshold']:.0%}")
    print(f"  end-to-end correct: {cumulative_correct}/{len(stream)} ({cumulative_correct/len(stream):.0%})")
    pre = sum(correct_over_time[:shift_at])
    post = sum(correct_over_time[shift_at:])
    print(f"    pre-shift:  {pre}/{shift_at}  ({pre/shift_at:.0%})")
    print(f"    post-shift: {post}/{len(stream)-shift_at}  ({post/(len(stream)-shift_at):.0%})")
    print(BAR)

    path = write_report(
        stream, shift_at, agreement_over_time, threshold_over_time,
        decision_over_time, shadow_over_time, correct_over_time, monitor)
    print(f"\nwrote {path}")


# ----------------------------- report -----------------------------
def _line_chart(series, n, y_max=1.0, shift_at=None):
    W, H = 720, 280
    ml, mr, mt, mb = 50, 18, 30, 36
    pw, ph = W - ml - mr, H - mt - mb
    X = lambda i: ml + pw * i / max(1, n - 1)
    Y = lambda v: mt + ph * (1 - max(0.0, min(1.0, v / y_max)))
    parts = [f'<rect width="{W}" height="{H}" fill="#fff" rx="12"/>']
    for tk in range(0, 11, 2):
        y = Y(tk / 10)
        parts.append(f'<line x1="{ml}" y1="{y:.1f}" x2="{ml+pw}" y2="{y:.1f}" stroke="#e6e3dc"/>')
        parts.append(f'<text x="{ml-6}" y="{y+4:.1f}" text-anchor="end" font-size="10" fill="#6b6f76">{tk*10}%</text>')
    for i in range(0, n + 1, max(1, n // 6)):
        parts.append(f'<text x="{X(i):.1f}" y="{mt+ph+18:.1f}" text-anchor="middle" font-size="10" fill="#6b6f76">{i}</text>')
    if shift_at is not None:
        x = X(shift_at)
        parts.append(f'<line x1="{x}" y1="{mt}" x2="{x}" y2="{mt+ph}" stroke="#b5532a" stroke-width="1.3" stroke-dasharray="4 3"/>')
        parts.append(f'<text x="{x+4}" y="{mt+12}" font-size="11" fill="#b5532a" font-weight="700">distribution shift</text>')
    for label, color, vals, dash in series:
        pts = " ".join(f"{X(i):.1f},{Y(v):.1f}" for i, v in enumerate(vals))
        da = 'stroke-dasharray="5 4"' if dash else ""
        parts.append(f'<polyline points="{pts}" fill="none" stroke="{color}" stroke-width="2.4" {da}/>')
    for i, (label, color, _, _) in enumerate(series):
        parts.append(f'<text x="{ml+pw}" y="{mt+12+i*16:.1f}" text-anchor="end" font-size="11.5" fill="{color}" font-weight="700">{label}</text>')
    parts.append(f'<text x="{ml}" y="{H-8}" font-size="11" fill="#6b6f76">流中第 i 道任务 →</text>')
    return ('<svg viewBox="0 0 720 280" width="100%" xmlns="http://www.w3.org/2000/svg" '
            'font-family="-apple-system,sans-serif">' + "".join(parts) + "</svg>")


def write_report(stream, shift_at, agreement, threshold, decisions, shadows, correct, monitor):
    n = len(stream)
    chart = _line_chart([
        ("agreement rate (滑动窗)", "#1f6f4f", agreement, False),
        ("auto-tuned threshold",     "#2563a6", threshold, True),
    ], n, 1.0, shift_at)

    pre_correct = sum(correct[:shift_at])
    post_correct = sum(correct[shift_at:])
    deferred = sum(1 for d in decisions if d != "apprentice")
    deferred_pre = sum(1 for d in decisions[:shift_at] if d != "apprentice")
    deferred_post = sum(1 for d in decisions[shift_at:] if d != "apprentice")
    r = monitor.report()

    rows = ""
    for i in range(n):
        cls = "ok" if correct[i] else "bad"
        sh = "🔍" if shadows[i] else ""
        dec = "🧑‍🎓 appr" if decisions[i] == "apprentice" else "🤖 defer"
        rows += (f'<tr class="{cls}"><td>{i+1}</td><td>{dec}</td><td>{sh}</td>'
                 f'<td>{threshold[i]:.0%}</td><td>{agreement[i]:.0%}</td>'
                 f'<td>{stream[i][:62]}{"…" if len(stream[i])>62 else ""}</td></tr>')

    doc = f'''<!DOCTYPE html><html lang="zh-CN"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Praxis v0.12 · QualityMonitor</title><style>
:root{{--ink:#15171a;--muted:#6b6f76;--line:#e6e3dc;--g:#1f6f4f;--r:#b5532a;--b:#2563a6;--bg:#faf9f6}}
body{{margin:0;background:var(--bg);color:var(--ink);font-family:-apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif;line-height:1.7}}
.wrap{{max-width:920px;margin:0 auto;padding:54px 24px 80px}}
.kick{{font-size:12.5px;letter-spacing:.16em;text-transform:uppercase;color:var(--g);font-weight:700;margin:0 0 12px}}
h1{{font-size:30px;margin:0 0 8px;font-weight:800;letter-spacing:-.01em}}
.sub{{color:var(--muted);margin:0 0 22px}}
h2{{font-size:20px;margin:34px 0 6px;padding-bottom:8px;border-bottom:2px solid var(--line)}} h2 .n{{color:var(--g);margin-right:8px}}
.chart{{background:#fff;border:1px solid var(--line);border-radius:14px;padding:16px;margin:14px 0}}
.cards{{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin:18px 0}}
.card{{background:#fff;border:1px solid var(--line);border-radius:12px;padding:14px 12px;text-align:center}}
.card .v{{font-size:24px;font-weight:800;color:var(--g)}} .card .v.r{{color:var(--r)}} .card .v.b{{color:var(--b)}}
.card .l{{font-size:11.5px;color:var(--muted);margin-top:3px}}
table{{width:100%;border-collapse:collapse;font-size:12.5px;background:#fff;border:1px solid var(--line);border-radius:10px;overflow:hidden;margin:14px 0}}
th,td{{padding:6px 11px;text-align:left;border-bottom:1px solid var(--line);vertical-align:top}}
thead th{{background:#f1efe9;font-size:12px}} tbody tr:last-child td{{border-bottom:none}}
tr.bad td{{background:#fbefe8}} tr.ok td{{background:#eef7f1}}
code{{background:#eee9df;padding:1px 5px;border-radius:5px;font-size:.85em}}
.note{{background:#eef7f1;border:1px solid #cfe6da;border-radius:12px;padding:15px 18px;margin:16px 0;font-size:14.5px}} .note b{{color:var(--g)}}
.subtle{{background:#fff8e6;border:1px solid #f0e3b8}} .subtle b{{color:#9a6b00}}
@media(max-width:620px){{.cards{{grid-template-columns:repeat(2,1fr)}}}}
a{{color:var(--g)}}
</style></head><body><div class="wrap">
<p class="kick">Praxis v0.12 · QualityMonitor(防 apprentice 静默漂移)</p>
<h1>分布漂了,monitor 自动收紧;apprentice 学回来,monitor 自动放松</h1>
<p class="sub">v0.9 让 apprentice 便宜了,v0.11 让它持久了。两个 win 都暗藏一个洞:<b>自信不等于对</b>。
生产里 task 分布会变,apprentice 可能自信地选错工具——信任层不会拦(授权和正确性是解耦的)。
v0.12 加一个 shadow-validation 监控器,~120 行,补这个洞。</p>

<h2><span class="n">①</span>核心曲线:漂移→收紧→学回→放松</h2>
<div class="chart">{chart}</div>
<div class="cards">
  <div class="card"><div class="v">{r["shadow_calls"]}</div><div class="l">shadow 调用次数</div></div>
  <div class="card"><div class="v r">{r["disagreements"]}</div><div class="l">老师不同意次数</div></div>
  <div class="card"><div class="v b">{monitor.base_threshold:.0%}→{r["current_threshold"]:.0%}</div><div class="l">阈值自动收紧</div></div>
  <div class="card"><div class="v">{r["agreement_rate"]:.0%}</div><div class="l">最终 agreement(末窗)</div></div>
</div>

<h2><span class="n">②</span>前后两个阶段对比</h2>
<table><thead><tr><th>阶段</th><th>对的</th><th>defer 给老师</th></tr></thead>
<tbody>
<tr><td>Phase A(老分布)</td><td>{pre_correct}/{shift_at}({pre_correct/shift_at:.0%})</td><td>{deferred_pre}/{shift_at}({deferred_pre/shift_at:.0%})</td></tr>
<tr><td>Phase B(漂后)</td><td>{post_correct}/{n-shift_at}({post_correct/(n-shift_at):.0%})</td><td>{deferred_post}/{n-shift_at}({deferred_post/(n-shift_at):.0%})</td></tr>
</tbody></table>
<div class="note"><b>读图:</b>红色虚线 = 分布在第 30 步漂。绿色 agreement 曲线开始下滑;蓝色 threshold 同步上升 → HybridReasoner 把更多任务 defer 给老师;每次 shadow 都顺便教 apprentice 一次 → 后半段 agreement 回升,threshold 自动回落。<br>
<b>整套是 v0.6 governor 的同一个动作</b>(probe + auto-throttle),上移到 reasoner 层,~120 行。</div>
<div class="note subtle"><b>架构含义:</b>v0.1 信任层管<b>能不能做</b>,v0.12 monitor 管<b>做得对不对</b>。两层正交。
<br>OpenClaw / Hermes 把决策正确性绑死在 LLM 上;Praxis 把"正确性"做成<b>可监控、可触发、可记录</b>的子系统——
agreement rate 是它的体温计,confidence threshold 是它的呼吸频率。</div>

<h2><span class="n">③</span>每一步的决定</h2>
<table>
<thead><tr><th>#</th><th>谁决的</th><th>shadow?</th><th>thr</th><th>agree</th><th>task</th></tr></thead>
<tbody>{rows}</tbody></table>

<p style="color:var(--muted);font-size:13px;margin-top:22px">复现:<code>python3 -m praxis.quality_demo</code> · 纯 Python / stdlib ·
返回 <a href="../praxis-architecture.html">架构文档</a></p>
</div></body></html>'''
    path = os.path.join(HERE, "quality_report.html")
    with open(path, "w") as f:
        f.write(doc)
    return path


if __name__ == "__main__":
    main()
