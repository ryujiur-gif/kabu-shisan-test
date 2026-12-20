"""使っていないお金の一部で、日経平均と同じ動きをする商品（日経225連動ETF）を持っていたら、の試算（2026-12-20）。

本体の売買や記録には影響しない。data/history.csv だけから、成績ページを作るたびに最初から計算し直す。
前の日の終わりに残っていた現金の決まった割合を、次の日の終わりまで日経平均で持ったとみなす概算。
手数料・税・ETFの保有費用・1口単位の端数は入れない。
"""
from kabu.ledger import START_CASH

RATIOS = [("3割", 0.3), ("半分", 0.5), ("全部", 1.0)]
DROP = 0.20     # 「大きく下がったら」の例（過去2年の日経平均の最大の下げは約22%）


def simulate(hist: list[dict], ratio: float) -> list[float]:
    """日ごとの総資産。初日は本体と同じ。"""
    v = [float(hist[0]["total"])]
    for a, b in zip(hist, hist[1:]):
        move = float(b["nikkei_close"]) / float(a["nikkei_close"]) - 1
        v.append(v[-1] + float(b["total"]) - float(a["total"]) + ratio * float(a["cash"]) * move)
    return v


def max_drop(values: list[float]) -> float:
    """いちばん高い時から、いちばん下がった幅（%）。元手も高値の候補に入れる。"""
    peak, worst = float(START_CASH), 0.0
    for x in values:
        peak = max(peak, x)
        worst = min(worst, (x / peak - 1) * 100)
    return worst


def summarize(hist: list[dict]) -> dict | None:
    if len(hist) < 2 or any(not float(h.get("nikkei_close") or 0) for h in hist):
        return None
    cash = float(hist[-1]["cash"])
    rows = []
    for name, r in [("なし（実際）", 0.0)] + RATIOS:
        v = simulate(hist, r)
        rows.append({"name": name, "total": int(round(v[-1])), "ret": (v[-1] / START_CASH - 1) * 100,
                     "drop": max_drop(v), "if_fall": -int(round(cash * r * DROP, -2))})
    return {"from": hist[0]["date"], "asof": hist[-1]["date"], "rows": rows,
            "bench_ret": (float(hist[-1]["benchmark_value"]) / START_CASH - 1) * 100}


def site_section(hist: list[dict]) -> str:
    s = summarize(hist)
    if not s:
        return ""
    md = lambda d: f"{int(d[5:7])}/{int(d[8:10])}"
    body = "".join(
        f"<tr><td>{x['name']}</td><td>{x['total']:,}円<small class='{'up' if x['ret'] >= 0 else 'down'}'>{x['ret']:+.2f}%</small></td>"
        f"<td>{x['drop']:.2f}%</td><td>{x['if_fall']:,}円</td></tr>" for x in s["rows"])
    return ("<section class='card'><h2>もしもの試算（使っていないお金で日経平均を持っていたら）</h2>"
            f"<p class='summary'>株を買わずに残っているお金の一部で、日経平均と同じ動きをする商品を {md(s['from'])} から持っていた場合です"
            f"（{md(s['asof'])} 時点・同じ間の日経平均は {s['bench_ret']:+.2f}%）。<b>実際の記録ではなく、上の成績には入っていません。</b></p>"
            "<div class='scroll'><table><tr><th>持つ割合</th><th>総資産</th><th>最大の<br>下げ幅</th>"
            f"<th>日経平均<br>{DROP:.0%}安なら</th></tr>{body}</table></div>"
            "<p class='sub' style='margin:8px 0 0'>多く持つほど、上がる時も下がる時も動きが大きくなります。"
            "「持つ割合」は残っているお金に対する割合、「最大の下げ幅」は途中でいちばん下がった幅、右端は今残っているお金で持っていた場合に増える損の目安です。手数料・税などを引かない、おおよその計算で、毎朝自動で更新します。</p></section>")
