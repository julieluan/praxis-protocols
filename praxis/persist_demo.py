"""
Praxis v0.11 — Compounding: persistent + signed-portable apprentice.

  Run:  python3 -m praxis.persist_demo

This closes one of v0.9's honest gaps. The "subscription gets cheaper over time"
claim only held within a single Python process — every restart was day-zero.
v0.11 makes apprentice state durable AND portable, with HMAC signing so a blob
moved between machines doesn't need a trusted carrier (same primitive as v0.7
SignedCanary, applied to a different kind of trained state).

Three things this demo proves:

  1. Restart-safety:  day 1 trains 6 examples → save; day 2 loads → smart.
  2. Tamper-detection: flip one weight on disk → load fails with a clear error.
  3. Wrong-key rejection: attacker's key cannot verify the publisher's blob.
"""

import json
import os
import tempfile

from praxis.apprentice import Apprentice, TOOLS
from praxis.persistence import (
    save_apprentice, load_apprentice, serialize_apprentice,
    sign_blob, verify_blob, DEFAULT_KEY,
)


BAR = "─" * 70


DAY1_DATA = [
    ("email bob@example.com saying the design review is on Friday", "net.smtp"),
    ("read /tmp/report.txt",                                          "fs.read"),
    ("calculate 17 * 23",                                             "cpu.transform"),
    ("send Alice an email summary",                                   "net.smtp"),
    ("write the status to /tmp/log.txt",                              "fs.write"),
    ("compute the average of 10 20 30",                               "cpu.transform"),
]
DAY2_DATA = [
    ("email carol@example.com about Friday's launch",                 "net.smtp"),
    ("read /tmp/notes.md",                                            "fs.read"),
    ("calculate 50 * 4",                                              "cpu.transform"),
    ("save the report to /tmp/weekly.md",                             "fs.write"),
]
TEST_TASKS = [
    "email someone@example.com about the meeting",
    "read /tmp/anything.txt",
    "calculate 100 + 200",
    "save my notes to /tmp/foo.md",
]


def _show(a, label):
    print(f"  {label}:")
    for task in TEST_TASKS:
        tool, conf, _ = a.predict(task)
        mark = "✓" if conf >= 0.55 else "·"
        print(f"    {mark} {tool:14s} ({conf:.0%})  ←  {task[:54]}")


def _avg_conf(a):
    return sum(a.predict(t)[1] for t in TEST_TASKS) / len(TEST_TASKS)


def main():
    tmpdir = tempfile.mkdtemp(prefix="praxis_v011_")
    state_path = os.path.join(tmpdir, "apprentice.json")
    print(BAR)
    print("Praxis v0.11 · Compounding (persistent + signed-portable apprentice)")
    print(f"State file: {state_path}")
    print(BAR)

    # ----- DAY 1 -----------------------------------------------------------
    print("\n[DAY 1] start a fresh apprentice; train on 6 examples; save (HMAC-signed).")
    a = Apprentice()
    _show(a, "before any training (random init)")
    avg_pre = _avg_conf(a)
    for task, tool in DAY1_DATA:
        a.update(task, tool)
    _show(a, "after day 1 training")
    avg_day1 = _avg_conf(a)
    save_apprentice(a, state_path, key=DEFAULT_KEY)
    size = os.path.getsize(state_path)
    print(f"  saved {size} bytes  ·  classes_seen={sorted(a.classes_seen)}  ·  updates={a.n_updates}")
    print(f"  avg confidence on test tasks: {avg_pre:.0%}  →  {avg_day1:.0%}")

    # ----- DAY 2: simulate restart -----------------------------------------
    print("\n[DAY 2] simulate process restart — load apprentice from disk.")
    del a                                          # gone
    a2 = load_apprentice(state_path, verify_key=DEFAULT_KEY)
    print(f"  loaded ok  ·  n_updates={a2.n_updates}  ·  classes={sorted(a2.classes_seen)}")
    _show(a2, "right after load (no extra training)")
    avg_day2_load = _avg_conf(a2)
    for task, tool in DAY2_DATA:
        a2.update(task, tool)
    _show(a2, "after day 2 training")
    avg_day2_after = _avg_conf(a2)
    save_apprentice(a2, state_path, key=DEFAULT_KEY)
    print(f"  saved · total updates: {a2.n_updates}")
    print(f"  avg confidence: load {avg_day2_load:.0%}  →  after more training {avg_day2_after:.0%}")

    # ----- TAMPER CHECK ----------------------------------------------------
    print("\n[TAMPER CHECK] flip ONE weight on disk; try to load.")
    with open(state_path) as f:
        blob = json.load(f)
    original_w = blob["W1"][0][0]
    blob["W1"][0][0] = original_w + 0.001          # tiny tweak
    with open(state_path, "w") as f:
        json.dump(blob, f)
    tamper_caught = False
    try:
        load_apprentice(state_path, verify_key=DEFAULT_KEY)
    except ValueError as e:
        tamper_caught = True
        print(f"  ✓ tampering detected: {e}")
    if not tamper_caught:
        print("  ✗ ARCHITECTURAL BUG: tampering not detected")

    # restore for next check
    save_apprentice(a2, state_path, key=DEFAULT_KEY)

    # ----- WRONG KEY -------------------------------------------------------
    print("\n[WRONG KEY] try to load with attacker's key.")
    wrong_caught = False
    try:
        load_apprentice(state_path, verify_key=b"attacker-does-not-have-it")
    except ValueError as e:
        wrong_caught = True
        print(f"  ✓ wrong-key load rejected: {e}")
    if not wrong_caught:
        print("  ✗ ARCHITECTURAL BUG: wrong-key load NOT rejected")

    # ----- SUMMARY ---------------------------------------------------------
    print()
    print(BAR)
    print("VERDICT")
    print(f"  blob size:           {size} bytes (tiny — JSON of weights + HMAC)")
    print(f"  signing primitive:   HMAC-SHA256 (same as v0.7 SignedCanary)")
    print(f"  restart-safe:        {'✓ yes' if a2.n_updates == len(DAY1_DATA)+len(DAY2_DATA) else '✗ NO'}  (n_updates={a2.n_updates})")
    print(f"  tamper-detected:     {'✓ yes' if tamper_caught else '✗ NO'}")
    print(f"  wrong-key rejected:  {'✓ yes' if wrong_caught else '✗ NO'}")
    print()
    print("  the v0.9 越用越省 claim now holds across restarts AND machines.")
    print(f"  share the trained apprentice: just copy {os.path.basename(state_path)} to another box.")
    print(BAR)

    write_report({
        "state_path": state_path, "size": size,
        "n_updates": a2.n_updates,
        "classes_seen": sorted(a2.classes_seen),
        "avg_pre": avg_pre, "avg_day1": avg_day1,
        "avg_day2_load": avg_day2_load, "avg_day2_after": avg_day2_after,
        "tamper_caught": tamper_caught, "wrong_caught": wrong_caught,
        "day1": DAY1_DATA, "day2": DAY2_DATA, "test": TEST_TASKS,
    })


HERE = os.path.dirname(os.path.abspath(__file__))

def write_report(R):
    rows = ""
    labels = [
        ("DAY 0 (random init)",          R["avg_pre"]),
        ("after DAY 1 training (6 ex)",  R["avg_day1"]),
        ("after restart + load",          R["avg_day2_load"]),
        ("after DAY 2 training (+4 ex)",  R["avg_day2_after"]),
    ]
    bar_max = 0.85
    chart_rows = ""
    for lab, v in labels:
        w = max(2, int(v / bar_max * 480))
        chart_rows += (f'<tr><td>{lab}</td>'
                       f'<td><div style="display:inline-block;width:{w}px;height:14px;background:#1f6f4f;border-radius:3px;vertical-align:middle"></div> {v:.0%}</td></tr>')

    doc = f'''<!DOCTYPE html><html lang="zh-CN"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Praxis v0.11 · Compounding</title><style>
:root{{--ink:#15171a;--muted:#6b6f76;--line:#e6e3dc;--g:#1f6f4f;--r:#b5532a;--b:#2563a6;--bg:#faf9f6}}
body{{margin:0;background:var(--bg);color:var(--ink);font-family:-apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif;line-height:1.7}}
.wrap{{max-width:880px;margin:0 auto;padding:54px 24px 80px}}
.kick{{font-size:12.5px;letter-spacing:.16em;text-transform:uppercase;color:var(--g);font-weight:700;margin:0 0 12px}}
h1{{font-size:30px;margin:0 0 8px;font-weight:800;letter-spacing:-.01em}}
.sub{{color:var(--muted);margin:0 0 22px}}
h2{{font-size:20px;margin:34px 0 6px;padding-bottom:8px;border-bottom:2px solid var(--line)}} h2 .n{{color:var(--g);margin-right:8px}}
table{{width:100%;border-collapse:collapse;font-size:13.5px;background:#fff;border:1px solid var(--line);border-radius:10px;overflow:hidden;margin:14px 0}}
th,td{{padding:9px 12px;text-align:left;border-bottom:1px solid var(--line);vertical-align:middle}}
thead th{{background:#f1efe9;font-size:12px}} tbody tr:last-child td{{border-bottom:none}}
code{{background:#eee9df;padding:1px 5px;border-radius:5px;font-size:.85em;font-family:"SF Mono",ui-monospace,Menlo,monospace}}
.cards{{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin:18px 0}}
.card{{background:#fff;border:1px solid var(--line);border-radius:12px;padding:14px 12px;text-align:center}}
.card .v{{font-size:24px;font-weight:800;color:var(--g)}} .card .v.r{{color:var(--r)}}
.card .l{{font-size:11.5px;color:var(--muted);margin-top:3px}}
.note{{background:#eef7f1;border:1px solid #cfe6da;border-radius:12px;padding:15px 18px;margin:16px 0;font-size:14.5px}} .note b{{color:var(--g)}}
.subtle{{background:#fff8e6;border:1px solid #f0e3b8}} .subtle b{{color:#9a6b00}}
@media(max-width:620px){{.cards{{grid-template-columns:repeat(2,1fr)}}}}
a{{color:var(--g)}}
</style></head><body><div class="wrap">
<p class="kick">Praxis v0.11 · Compounding(把 v0.9 的 "越用越省" 兑现)</p>
<h1>训好的 apprentice 重启不归零,跨机器还能签着搬</h1>
<p class="sub">v0.9 的"subscription 越用越省"在一个 Python 进程里成立,关掉就归零——这是 hollow claim。
v0.11 用 ~120 行加一个签名 JSON 落盘,把这事兑现:重启拿起来继续学,跨机器移植不用信任传输方。</p>

<h2><span class="n">①</span>四个里程碑的平均信心(在 4 个未训过的测试任务上)</h2>
<table><tbody>{chart_rows}</tbody></table>

<h2><span class="n">②</span>三项硬证据</h2>
<div class="cards">
  <div class="card"><div class="v">{R["size"]:,}</div><div class="l">JSON+HMAC 文件大小(字节)</div></div>
  <div class="card"><div class="v">{R["n_updates"]}</div><div class="l">跨 DAY 累计更新次数(应=10)</div></div>
  <div class="card"><div class="v {'r' if not R['tamper_caught'] else ''}">{('✓ ' if R['tamper_caught'] else '✗ ')}YES</div><div class="l">改一个权重 → 验签失败</div></div>
  <div class="card"><div class="v {'r' if not R['wrong_caught'] else ''}">{('✓ ' if R['wrong_caught'] else '✗ ')}YES</div><div class="l">攻击者的钥匙 → 拒绝加载</div></div>
</div>

<h2><span class="n">③</span>设计含义(最小动作,最大杠杆)</h2>
<div class="note"><b>这是补 v0.9 的洞,不是新加一层。</b>v0.9 说"用得越多越省钱",但 apprentice 重启就归零。
v0.11 用最小 footprint 把这事兑现:序列化、HMAC 签名、verify-on-load —— 全部走 stdlib,~120 行。<br>
副产物:apprentice 可以<b>当文件传</b>。一个团队训出来的 apprentice,签名后丢给另一个团队的 Claude Code 直接用,
对方靠验签就能确认没被中间人篡改。这是 v0.7 SignedCanary 同款 HMAC,但用在了一个不同的 trained state 上。</div>
<div class="note subtle"><b>下一步的明显演化:</b>把 MCP server 也接入持久化(<code>PRAXIS_APPRENTICE_STATE</code> 环境变量指文件路径),
那 <code>claude mcp add praxis</code> 之后的每个 Claude Code session 都从用户上次留下的 apprentice 继续 ——
真正的"订阅越用越省"在生产里成立。</div>

<p style="color:var(--muted);font-size:13px;margin-top:22px">复现:<code>python3 -m praxis.persist_demo</code> · 纯 Python / stdlib ·
返回 <a href="../praxis-architecture.html">架构文档</a></p>
</div></body></html>'''
    path = os.path.join(HERE, "persist_report.html")
    with open(path, "w") as f:
        f.write(doc)
    print(f"\nwrote {path}")
    return path


if __name__ == "__main__":
    main()
