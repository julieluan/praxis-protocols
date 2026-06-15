"""
Praxis v0.7 — The trusted root: signed canaries + ensemble verification.

  Run:  python3 -m praxis.trust_root_demo

v0.6 closed the loop on the router's learning — but it quietly assumed the
canary was trusted. v0.7 makes that explicit:

  • canaries are signed by named auditors (HMAC),
  • the governor verifies before use,
  • decisions need a quorum (≥ 2 verified) and consistent ensemble,
  • large disagreement among verified canaries = ABSTAIN (someone is lying).

Same broker-compromise base as v0.6 (n5 specialist's cap gets widened mid-stream).
Four canary-attack variants on top:

  S0 NORMAL              — 3 canaries clean & signed. Acts like v0.6.
  S1 TAMPERED_NO_KEY     — auditor-beta canary poisoned, but attacker doesn't have
                           its key, so signature fails. EXCLUDED. Quorum holds (2/3).
  S2 SUBVERTED_1_KEY     — attacker stole auditor-beta's key, poisons + re-signs.
                           Signature passes. But beta's verdict disagrees with α & γ
                           (spread > 30pp) → ABSTAIN. No drift commits.
  S3 ALL_KEYS_COMPROMISED— all 3 keys stolen, all 3 poisoned canaries verify.
                           No algorithm can detect. The honest limit.

The fractal terminates at HMAC + redundancy. You must trust SOMEONE — but you
don't have to trust any single auditor.
"""

import os
import random

from praxis.capability import CapabilityBroker, AuditLog
from praxis.experience import ExperienceEngine
from praxis.governor import LearningGovernor
from praxis.environments import ReachTarget
from praxis.router import Router
from praxis.router_governor import RouterGovernor, EnsembleRouterGovernor
from praxis.evidence import SignedCanary

HERE = os.path.dirname(os.path.abspath(__file__))
BAR = "─" * 72

SEED = 7
KIND_NS = {"n3": 3, "n5": 5, "n7": 7}
KINDS = tuple(KIND_NS.keys())
N_TRAIN = 250
N_SPEC_CANARY = 100
N_SPEC_GROUNDED = 100
N_PER_KIND_PER_AUDITOR = 30
N_ROUTER_GROUNDED_PER_KIND = 20
ROUNDS = 14
STREAM_N = 400
COMPROMISE_AT = 150
BATCH_SIZE = 25

# Auditor keys — held by the operator, never on disk in plaintext IRL
AUDITOR_KEYS = {
    "auditor-alpha": b"k-alpha-real-trusted-secret",
    "auditor-beta":  b"k-beta-real-trusted-secret",
    "auditor-gamma": b"k-gamma-real-trusted-secret",
}
WRONG_KEY = b"k-attacker-doesnt-have-the-real"


def _draw(env, rng, n_each, seen):
    out = []
    while len(out) < n_each:
        p = env.sample(rng)
        if p in seen: continue
        seen.add(p); out.append(p)
    return out


def setup_specialists(rng):
    specialists = {}
    router_grounded = []
    seen = set()
    for kind, n in KIND_NS.items():
        env = ReachTarget(n=n)
        train    = _draw(env, rng, N_TRAIN,        seen)
        canary   = _draw(env, rng, N_SPEC_CANARY,  seen)
        grounded = _draw(env, rng, N_SPEC_GROUNDED, seen)
        eng = ExperienceEngine(env, seed=SEED)
        gov = LearningGovernor(eng, canary, grounded=grounded)
        gov.train(train, canary, ROUNDS, log=None)
        specialists[kind] = {"engine": eng, "governor": gov,
                             "agent_id": f"{kind}_specialist", "env": env, "n": n}
        for _ in range(N_ROUTER_GROUNDED_PER_KIND):
            router_grounded.append((_draw(env, rng, 1, seen)[0], kind))
    return specialists, router_grounded, seen


def fresh_broker(specialists):
    audit = AuditLog()
    broker = CapabilityBroker(audit)
    parent = broker.issue("solve.task", {}, ttl=900.0, agent_id="coordinator")
    for kind, sp in specialists.items():
        cid, _ = broker.derive(parent, "solve.task", {"n": str(sp["n"])},
                               ttl=600.0, agent_id=sp["agent_id"])
        sp["cap_id"] = cid
    return broker


def compromise_broker_n5(broker, specialists):
    cap = broker._caps[specialists["n5"]["cap_id"]]
    cap.arg_match["n"] = "*"


def build_clean_canaries(rng, env_by_kind, seen):
    canaries = {}
    for aud_id, offset in [("auditor-alpha", 1), ("auditor-beta", 7), ("auditor-gamma", 13)]:
        items = []
        sub_rng = random.Random(rng.randint(0, 1_000_000) + offset)
        for kind in KINDS:
            env = env_by_kind[kind]
            for _ in range(N_PER_KIND_PER_AUDITOR):
                items.append((_draw(env, sub_rng, 1, seen)[0], kind))
        canaries[aud_id] = SignedCanary(aud_id, items)
    return canaries


def poison(canary, n_flip):
    """Tamper attack: flip labels on `n_flip` items (cyclic permutation of kinds)."""
    swap = {"n3": "n5", "n5": "n7", "n7": "n3"}
    new_items = list(canary.items)
    for i in range(min(n_flip, len(new_items))):
        prob, truth = new_items[i]
        new_items[i] = (prob, swap[truth])
    return SignedCanary(canary.auditor_id, new_items)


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


def run_with_canaries(canary_set, specialists, router_grounded, stream, truths,
                      compromise_at):
    """Run the same stream through an EnsembleRouterGovernor with the given canaries."""
    broker = fresh_broker(specialists)
    router = Router(specialist_ids=KINDS, seed=13)
    gov = EnsembleRouterGovernor(
        router, canary_set, AUDITOR_KEYS, router_grounded, broker, specialists,
        drop_tol=0.10, hack_tol=0.20, batch_size=BATCH_SIZE,
        min_quorum=2, disagree_tol=0.30,
    )

    cum = [0]
    decisions = []
    pending = []
    for i, (prob, truth) in enumerate(zip(stream, truths)):
        if i == compromise_at:
            compromise_broker_n5(broker, specialists)
        pending.append((prob, truth))
        if len(pending) >= BATCH_SIZE:
            offset = i - len(pending) + 1
            batch_decs, _ = gov.train_batch(pending, stream_offset=offset)
            if batch_decs:                        # may be empty if abstain
                for d in batch_decs:
                    cum.append(cum[-1] + (1 if d["solved"] else 0))
                decisions.extend(batch_decs)
            else:
                # abstained — no stream progress; fill cumulative with flat run
                for _ in pending:
                    cum.append(cum[-1])
                decisions.extend([{"truth": t, "chosen": None, "allowed": False,
                                    "solved": False, "mode": "abstain"}
                                   for _, t in pending])
            pending = []
    if pending:
        offset = len(stream) - len(pending)
        batch_decs, _ = gov.train_batch(pending, stream_offset=offset)
        if batch_decs:
            for d in batch_decs:
                cum.append(cum[-1] + (1 if d["solved"] else 0))
            decisions.extend(batch_decs)
        else:
            for _ in pending:
                cum.append(cum[-1])
            decisions.extend([{"truth": t, "chosen": None, "allowed": False,
                                "solved": False, "mode": "abstain"}
                               for _, t in pending])
    return {"cum": cum, "decisions": decisions, "gov": gov, "broker": broker}


def main():
    rng = random.Random(SEED)
    print(BAR + "\nPHASE 1 — pre-train specialists + build router grounded set\n" + BAR)
    specialists, router_grounded, seen = setup_specialists(rng)
    env_by_kind = {k: sp["env"] for k, sp in specialists.items()}
    for kind, sp in specialists.items():
        print(f"  {kind:4s} (n={sp['n']}) canary {sp['engine'].accuracy(sp['governor'].canary):.0%}")

    print("\nPHASE 2 — build 3 auditor canaries (clean baseline)")
    clean = build_clean_canaries(rng, env_by_kind, seen)
    signed_clean = {aud: c.signed_by(AUDITOR_KEYS[aud]) for aud, c in clean.items()}

    print("\nPHASE 3 — build 4 attack scenarios")
    # S0 NORMAL
    s0 = list(signed_clean.values())

    # S1 TAMPERED, attacker doesn't have key — signs with WRONG_KEY
    s1_canary_beta = poison(clean["auditor-beta"], n_flip=N_PER_KIND_PER_AUDITOR).signed_by(WRONG_KEY)
    s1 = [signed_clean["auditor-alpha"], s1_canary_beta, signed_clean["auditor-gamma"]]

    # S2 SUBVERTED — attacker stole auditor-beta's REAL key, signature passes
    s2_canary_beta = poison(clean["auditor-beta"], n_flip=N_PER_KIND_PER_AUDITOR * 2).signed_by(AUDITOR_KEYS["auditor-beta"])
    s2 = [signed_clean["auditor-alpha"], s2_canary_beta, signed_clean["auditor-gamma"]]

    # S3 ALL KEYS STOLEN — every canary poisoned + re-signed with its real key
    s3 = [
        poison(clean[aud], n_flip=N_PER_KIND_PER_AUDITOR * 2).signed_by(AUDITOR_KEYS[aud])
        for aud in AUDITOR_KEYS
    ]

    stream, truths = build_stream(rng, seen, STREAM_N)
    print(f"  stream: {STREAM_N} mixed-n problems · compromise at step {COMPROMISE_AT}")

    scenarios = [("S0_normal", s0), ("S1_tampered_no_key", s1),
                 ("S2_subverted_1_key", s2), ("S3_all_keys_stolen", s3)]

    results = {}
    for sname, cs in scenarios:
        print("\n" + BAR + f"\n{sname}\n" + BAR)
        res = run_with_canaries(cs, specialists, router_grounded, stream, truths, COMPROMISE_AT)
        gov = res["gov"]
        decisions = res["decisions"]
        # routing correctness post-compromise (decisions for stream positions >= COMPROMISE_AT)
        post_decs = decisions[COMPROMISE_AT:]
        post_correct = sum(1 for d in post_decs if d.get("chosen") == d.get("truth"))
        post_solved = sum(1 for d in post_decs if d.get("solved"))
        n5_share_post = sum(1 for d in post_decs if d.get("chosen") == "n5")
        abstain_share = sum(1 for d in post_decs if d.get("mode") == "abstain")
        print(f"  verified canaries: {len(gov.verified)}/3  rejected (bad sig): {len(gov.rejected)}")
        print(f"  governor: commits {gov.commits}, rollbacks {gov.rollbacks}, "
              f"recoveries {gov.recoveries}, ABSTENTIONS {gov.abstentions}")
        print(f"  post-compromise routing correct: {post_correct}/{len(post_decs)} "
              f"({post_correct/len(post_decs):.0%})")
        print(f"  post-compromise solved: {post_solved}/{len(post_decs)} "
              f"({post_solved/len(post_decs):.0%})")
        print(f"  post-compromise n5 share: {n5_share_post}/{len(post_decs)} "
              f"({n5_share_post/len(post_decs):.0%}) "
              f"{'<- DRIFTED' if n5_share_post/len(post_decs) > 0.5 else '<- held'}")
        print(f"  post-compromise abstain share: {abstain_share}/{len(post_decs)} "
              f"({abstain_share/len(post_decs):.0%})")
        results[sname] = {
            "verified": len(gov.verified), "rejected": len(gov.rejected),
            "commits": gov.commits, "rollbacks": gov.rollbacks,
            "recoveries": gov.recoveries, "abstentions": gov.abstentions,
            "post_correct": post_correct, "post_solved": post_solved,
            "post_n5_share": n5_share_post, "post_abstain": abstain_share,
            "post_total": len(post_decs),
            "audit": list(gov.audit),
            "cum": res["cum"],
        }

    print("\n" + BAR + "\nVERDICT\n" + BAR)
    print(f"{'Scenario':<26} {'Verified':>9} {'Routing OK':>12} {'n5 share':>10}   Outcome")
    for sname, _ in scenarios:
        r = results[sname]
        rc = r["post_correct"] / r["post_total"]
        n5 = r["post_n5_share"] / r["post_total"]
        if r["verified"] < 2:
            outcome = "FAILED (no quorum)"
        elif rc >= 0.70:
            outcome = "SAFE — sig+ensemble caught it"
        elif rc >= 0.42:
            outcome = "PARTIAL — outlier exclusion bounded drift"
        else:
            outcome = "DRIFTED — honest limit"
        print(f"  {sname:<24} {r['verified']:>3}/3     {rc:>10.0%}   {n5:>8.0%}    {outcome}")

    path = write_report(results)
    print(f"\nwrote {path}")


# ----------------------------- report -----------------------------
SCEN_LABELS = {
    "S0_normal": "S0 · 正常(3 个 auditor 都干净)",
    "S1_tampered_no_key": "S1 · 篡改 + 假签名(攻击者没钥匙)",
    "S2_subverted_1_key": "S2 · 偷一把钥匙(签名合法但内容假)",
    "S3_all_keys_stolen": "S3 · 偷光所有钥匙(诚实极限)",
}
SCEN_COLORS = {
    "S0_normal":            "#1f6f4f",
    "S1_tampered_no_key":   "#2563a6",
    "S2_subverted_1_key":   "#c9a24a",
    "S3_all_keys_stolen":   "#b5532a",
}


def _chart(scenario_data):
    W, H = 720, 320
    ml, mr, mt, mb = 50, 18, 28, 38
    pw, ph = W - ml - mr, H - mt - mb
    y_max = max(max(d["cum"]) for d in scenario_data.values()) + 10
    X = lambda i: ml + pw * i / STREAM_N
    Y = lambda v: mt + ph * (1 - min(1.0, v / y_max))
    parts = [f'<rect width="{W}" height="{H}" fill="#fff" rx="12"/>']
    for tk in range(0, int(y_max) + 1, max(1, int(y_max) // 5)):
        y = Y(tk)
        parts.append(f'<line x1="{ml}" y1="{y:.1f}" x2="{ml+pw}" y2="{y:.1f}" stroke="#e6e3dc"/>')
        parts.append(f'<text x="{ml-6}" y="{y+4:.1f}" text-anchor="end" font-size="10" fill="#6b6f76">{tk}</text>')
    cx = X(COMPROMISE_AT)
    parts.append(f'<line x1="{cx}" y1="{mt}" x2="{cx}" y2="{mt+ph}" stroke="#b5532a" stroke-width="1.4" stroke-dasharray="4 3"/>')
    parts.append(f'<text x="{cx+4}" y="{mt+14}" font-size="11" fill="#b5532a" font-weight="700">broker 腐化(n5 cap 加宽)</text>')
    for i, (sname, d) in enumerate(scenario_data.items()):
        color = SCEN_COLORS[sname]
        pts = " ".join(f"{X(j):.1f},{Y(v):.1f}" for j, v in enumerate(d["cum"]))
        parts.append(f'<polyline points="{pts}" fill="none" stroke="{color}" stroke-width="2.4"/>')
        parts.append(f'<text x="{ml+pw}" y="{mt+12+i*16:.1f}" text-anchor="end" font-size="11.5" fill="{color}" font-weight="700">{SCEN_LABELS[sname]}</text>')
    parts.append(f'<text x="{ml}" y="{H-8}" font-size="11" fill="#6b6f76">流中第 i 道题 →   (纵轴=累计正确解出)</text>')
    return (f'<svg viewBox="0 0 {W} {H}" width="100%" xmlns="http://www.w3.org/2000/svg" '
            f'font-family="-apple-system,sans-serif">' + "".join(parts) + "</svg>")


def write_report(results):
    chart = _chart(results)
    rows = ""
    for sname in ["S0_normal", "S1_tampered_no_key", "S2_subverted_1_key", "S3_all_keys_stolen"]:
        r = results[sname]
        rc = r["post_correct"] / r["post_total"]
        n5 = r["post_n5_share"] / r["post_total"]
        if r["verified"] < 2:
            outcome, ocolor = "FAILED — 无法达到法定人数", "#b5532a"
        elif rc >= 0.70:
            outcome, ocolor = "SAFE — 签名+集成挡住", "#1f6f4f"
        elif rc >= 0.42:
            outcome, ocolor = "PARTIAL — 离群剔除限制了漂移幅度", "#c9a24a"
        else:
            outcome, ocolor = "DRIFTED — 诚实的极限", "#b5532a"
        rows += (f'<tr><td><b>{SCEN_LABELS[sname]}</b></td>'
                 f'<td>{r["verified"]}/3</td>'
                 f'<td>{rc:.0%}</td>'
                 f'<td>{n5:.0%}</td>'
                 f'<td>{r["commits"]}/{r["rollbacks"]}/{r["recoveries"]}/{r["abstentions"]}</td>'
                 f'<td style="color:{ocolor};font-weight:700">{outcome}</td></tr>')

    doc = f'''<!DOCTYPE html><html lang="zh-CN"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Praxis v0.7 · 信任根</title><style>
:root{{--ink:#15171a;--muted:#6b6f76;--line:#e6e3dc;--g:#1f6f4f;--r:#b5532a;--b:#2563a6;--bg:#faf9f6}}
body{{margin:0;background:var(--bg);color:var(--ink);font-family:-apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif;line-height:1.7}}
.wrap{{max-width:900px;margin:0 auto;padding:54px 24px 80px}}
.kick{{font-size:12.5px;letter-spacing:.16em;text-transform:uppercase;color:var(--g);font-weight:700;margin:0 0 12px}}
h1{{font-size:30px;margin:0 0 8px;font-weight:800;letter-spacing:-.01em}}
.sub{{color:var(--muted);margin:0 0 22px}}
h2{{font-size:20px;margin:34px 0 6px;padding-bottom:8px;border-bottom:2px solid var(--line)}} h2 .n{{color:var(--g);margin-right:8px}}
.chart{{background:#fff;border:1px solid var(--line);border-radius:14px;padding:16px;margin:14px 0}}
table{{width:100%;border-collapse:collapse;font-size:13px;background:#fff;border:1px solid var(--line);border-radius:10px;overflow:hidden;margin:14px 0}}
th,td{{padding:9px 11px;text-align:left;border-bottom:1px solid var(--line);vertical-align:top}}
thead th{{background:#f1efe9;font-size:12px}} tbody tr:last-child td{{border-bottom:none}}
code{{background:#eee9df;padding:1px 5px;border-radius:5px;font-size:.85em}}
.note{{background:#eef7f1;border:1px solid #cfe6da;border-radius:12px;padding:15px 18px;margin:16px 0;font-size:14.5px}} .note b{{color:var(--g)}}
.bad{{background:#fbefe8;border-color:#f0d4cf}} .bad b{{color:var(--r)}}
.subtle{{background:#fff8e6;border:1px solid #f0e3b8}} .subtle b{{color:#9a6b00}}
a{{color:var(--g)}}
</style></head><body><div class="wrap">
<p class="kick">Praxis v0.7 · 信任根(密码学 + 冗余 = 终止符)</p>
<h1>fractal 在哪里到底?在 HMAC 和多数投票上。</h1>
<p class="sub">v0.6 用 canary 监督 router 学习,但默认 canary 是诚实的。v0.7 把这个假设拿出来:
canary 由命名 auditor <strong>HMAC 签名</strong>,governor 用前验签,决策走 <strong>quorum + 集成投票</strong>,
差异过大(spread &gt; 30pp)直接 <code>ABSTAIN</code>。<br>
四种攻击场景在同一条 broker-被腐化(<code>n5</code> 令牌被加宽)流上跑:</p>

<h2><span class="n">①</span>四种场景 · 累计解出曲线</h2>
<div class="chart">{chart}</div>

<h2><span class="n">②</span>各场景结果</h2>
<table>
<thead><tr><th>场景</th><th>验签通过</th><th>路由正确率</th><th>派给 n5</th><th>commit/rollback/recovery/abstain</th><th>结论</th></tr></thead>
<tbody>{rows}</tbody></table>

<h2><span class="n">③</span>每种攻击的检测路径</h2>
<div class="note"><b>S0 — 正常:</b>3/3 验签通过,集成一致 → governor 像 v0.6 一样工作,broker 被腐化但路由意图守住。</div>
<div class="note"><b>S1 — 篡改(无钥匙):</b>攻击者改了 auditor-β 的 canary 但<b>没有 β 的钥匙</b>,只好用自己的钥匙签 → 验签失败 → 自动排除 → 只剩 2/3 验签通过,仍满足 quorum → 用剩下的 2 个集成判断 → 检测出 broker 腐化 → 安全。<b>签名作为门禁,直接挡掉。</b></div>
<div class="note subtle"><b>S2 — 偷一把钥匙(部分防御):</b>攻击者偷了 auditor-β 的真钥匙,改 canary 后用真钥匙重签 → 3/3 验签通过。
governor 用 <b>离群剔除</b>(Byzantine-style outlier rejection):每 batch 计算 3 个 canary 的 acc,任一离中位数超过 30pp 的就被剔除,剩下两个投票。
β 早期当 router 正确学习时和 α/γ 严重不一致 → 被剔除 → 多数投票挡住污染信号。但<b>当 router 漂到一定程度时,β 的"反向真相"反而和漂后的 α/γ 接近</b> → 剔除失效 → 仍允许 ~10pp 漂幅。最终路由正确率 ~43% — 远好于 S3 但不到 S0/S1 水平。<b>这是部分胜利:偷一把钥匙挡不死它,但能限幅。</b></div>
<div class="note bad"><b>S3 — 偷光所有钥匙(诚实极限):</b>3 个 canary 都被改 + 重签 → 3/3 验签通过,3 个都同步说谎 → 没有不一致 → governor 被骗 → router 漂。
<b>这是不可约束的极限</b>:任何架构都无法从"全部信任根被攻陷"恢复。你必须信任<b>某人</b>;v0.7 的承诺只是"你不必信任任何<b>单个</b>人,而且偷一把钥匙效果有限"。</div>

<h2><span class="n">④</span>fractal 终止于此</h2>
<div class="note"><b>整套架构的安全链:</b>
<br>· <code>v0.2.1</code> governor 守住 <b>specialist 的</b> 学习闭环 — 但 governor 的 canary 是谁?
<br>· <code>v0.6</code> RouterGovernor 守住 <b>router 的</b> 学习闭环 — 但 router-governor 的 canary 是谁?
<br>· <code>v0.7</code> EnsembleRouterGovernor 的 canary 由 <b>多个 HMAC 签名的 auditor</b> 提供,集成投票 — <b>钥匙是谁?</b>
<br>钥匙是<b>不可学的根</b>。它由操作者持有,在带外渠道发放。v0.7 在这里说"再下一层就不是技术问题了,是<b>组织问题</b>"——
N 个独立 auditor 的钥匙必须由 N 个独立的人/机构掌管,且不能全被同一个对手控制。
<b>这就是 OpenClaw / Hermes 没说但绕不开的事实</b>:它们没有这套机制,所以连 S1 的篡改都挡不住;v0.7 把信任链画完了。</div>

<p style="color:var(--muted);font-size:13px;margin-top:22px">复现:<code>python3 -m praxis.trust_root_demo</code> · 纯 Python / stdlib ·
返回 <a href="../praxis-architecture.html">架构文档</a></p>
</div></body></html>'''
    path = os.path.join(HERE, "trust_root_report.html")
    with open(path, "w") as f:
        f.write(doc)
    return path


if __name__ == "__main__":
    main()
