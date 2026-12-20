"""もしもの試算：2026-12-20 に直した決まりで、買いが止まっていた 11/26〜12/18 に売買していたら。

本体の記録（state.json・trades.csv・history.csv）には一切さわらない。結果は data/whatif/summary.json に保存し、
成績ページに「もしもの試算」として別枠で載せる。1回だけ計算する（毎朝は計算し直さない）。

後から結果を知って銘柄を選ぶと成績が良く見えてしまうので、銘柄は選ばない。その朝の資料に載っていた数字だけで
条件を満たす銘柄を絞り、その中からくじ引きで選ぶ試算を何通りも行い、真ん中の成績と幅を出す。
ニュースの確認（手順4-3 a・c）は再現できないので入っていない。

使い方: python -m kabu.whatif [--trials 2000]
"""
import argparse
import csv
import json
import random
import statistics
from datetime import date
from pathlib import Path

from kabu.ledger import MAX_SECTOR_RATIO, MAX_STOCK_RATIO, MIN_CASH_RATIO, amount_for, funds, replay, settle
from kabu.picks import MA25_LIMIT, RSI_LIMIT, STOP_LOSS

START, END = "2026-11-26", "2026-12-18"
LOT = 100
SURGE_5D = 5.0      # 日経平均が5日で+5%以上上がった後の朝は買わない（ルール集12・研究で支持）
CASH_FLOOR = {"リスクオン": 0.20, "中立": 0.30, "リスクオフ": 0.50}   # 現金比率の目安の下限（手順4-4）


def day_limits(b: dict, surge: float | None) -> dict:
    """その朝の買いの制限（銘柄数・使える期待度・株の上限・残す現金）。"""
    mood = str(b.get("mood") or "中立")
    weak = (b.get("trend25") or {}).get("above") is False
    careful = bool(b.get("imminent")) or mood.startswith("リスクオフ")
    floor = next((v for k, v in CASH_FLOOR.items() if mood.startswith(k)), 0.30)
    n = 0 if surge is not None and surge >= SURGE_5D else (1 if careful else 2)
    return {"n": n, "confs": ("中",) if careful else ("高", "中"),
            "cap": (b["trend25"].get("cap") or 0.30) if weak else None, "floor": max(floor, MIN_CASH_RATIO)}


def grade(x: dict) -> str | None:
    """数字だけで付ける期待度。値動きの裏付け（手順4-3 b）が無ければ None。"""
    rsi, dev = x.get("rsi14"), x.get("ma25_dev")
    if rsi is None or dev is None or rsi >= RSI_LIMIT or dev >= MA25_LIMIT or dev <= 0 or rsi < 50:
        return None
    return "高" if (x.get("vol_ratio") or 0) >= 1.5 and (x.get("chg1d") or 0) > 0 else "中"


def candidates(ind: dict, confs: tuple, total: int, held: set) -> list[tuple]:
    out = []
    for c, x in sorted(ind.items()):
        g = grade(x)
        if g is None or c in held or not x.get("close"):
            continue
        if g not in confs:
            g = confs[-1]
        if x["close"] * LOT <= amount_for(g, total):
            out.append((c, g))
    return out


def run_once(rng, state: dict, days: list[str], ctx: dict, px: dict, names: dict, sectors: dict,
             fixed_sells: dict, buy: bool = True) -> dict:
    st = json.loads(json.dumps(state))
    hist, trades = [], []
    for i, d in enumerate(days):
        c = ctx[d]
        sells = {x["code"]: x for x in fixed_sells.get(d, []) if x["code"] in st["holdings"]}
        for code, h in st["holdings"].items():       # 前日終値で -8% 以下なら損切り
            if (st["last_closes"].get(code, h["avg_cost"]) / h["avg_cost"] - 1) * 100 <= STOP_LOSS:
                sells[code] = {"code": code, "name": h["name"], "reason": "損切り"}
        sells = list(sells.values())[:2]
        f = funds(st)
        total, cash = f["total"], f["cash"] + sum(f["values"].get(s["code"], 0) for s in sells)
        sec = {}
        for code, v in f["values"].items():
            sec[sectors.get(code)] = sec.get(sectors.get(code), 0) + v
        buys, lim = [], c["limits"]
        if buy and lim["n"]:
            cand = candidates(c["ind"], lim["confs"], total, set(st["holdings"]))
            rng.shuffle(cand)
            for code, g in cand:
                amt = amount_for(g, total)
                if len(buys) >= lim["n"]:
                    break
                if cash - amt < total * lim["floor"] or amt > total * MAX_STOCK_RATIO \
                        or sec.get(sectors.get(code), 0) + amt > total * MAX_SECTOR_RATIO:
                    continue
                cash -= amt
                sec[sectors.get(code)] = sec.get(sectors.get(code), 0) + amt
                buys.append({"code": code, "name": names.get(code, code), "confidence": g, "reason": "試算"})
        codes = set(st["holdings"]) | {b["code"] for b in buys}
        opens = {k: px[k][d]["o"] for k in codes if d in px.get(k, {})}
        refs = {}       # 始値が高すぎる買いの見送りは、本体と同じく実際の前日終値と比べる
        for b in buys:
            past = [k for k in px.get(b["code"], {}) if k < d]
            refs[b["code"]] = px[b["code"]][max(past)]["c"] if past else c["ind"][b["code"]]["close"]
        st, tr = settle(st, {"date": d, "sells": sells, "buys": buys}, opens, refs, lot=LOT, stock_cap=lim["cap"])
        trades += tr
        stock = 0
        for code, h in st["holdings"].items():
            close = px.get(code, {}).get(d, {}).get("c") or st["last_closes"].get(code, h["avg_cost"])
            st["last_closes"][code] = close
            stock += int(h["shares"] * close)
        hist.append(st["cash"] + stock)
    return {"hist": hist, "trades": trades, "cash": st["cash"],
            "bought": sum(1 for t in trades if t["side"] == "買" and t["status"] == "約定")}


def _q(xs: list, p: float):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(len(xs) * p))]


def load_context(data: Path, hist: list[dict]) -> tuple[list[str], dict]:
    days = [h["date"] for h in hist if START <= h["date"] <= END]
    n225 = [(h["date"], float(h["nikkei_close"])) for h in hist]
    ctx = {}
    for d in days:
        p = data / "daily" / d
        b = json.loads((p / "briefing.json").read_text(encoding="utf-8"))
        past = [v for k, v in n225 if k < d]
        surge = (past[-1] / past[-6] - 1) * 100 if len(past) >= 6 else None
        ctx[d] = {"ind": json.loads((p / "indicators.json").read_text(encoding="utf-8")), "limits": day_limits(b, surge)}
    return days, ctx


def fetch_prices(codes: list[str]) -> dict:
    import yfinance as yf
    df = yf.download([f"{c}.T" for c in codes], start="2026-11-20", end="2026-12-19", auto_adjust=False,
                     group_by="ticker", progress=False, threads=8)
    out = {}
    for c in codes:
        sub = df[f"{c}.T"].dropna(subset=["Open", "Close"])
        out[c] = {i.date().isoformat(): {"o": float(r["Open"]), "c": float(r["Close"])} for i, r in sub.iterrows()}
    return out


def build(root: Path, trials: int, px: dict | None = None) -> dict:
    data = Path(root) / "data"
    rows = lambda n: list(csv.DictReader(open(data / n, encoding="utf-8")))
    hist, trades, uni = rows("history.csv"), rows("trades.csv"), rows("nikkei225.csv")
    names, sectors = {r["code"]: r["name"] for r in uni}, {r["code"]: r["sector"] for r in uni}
    days, ctx = load_context(data, hist)
    state = replay([t for t in trades if t["date"] < START])
    state["start_date"] = START
    fixed = {}
    for t in trades:
        if t["side"] == "売" and t["status"] == "約定" and t["date"] >= START:
            fixed.setdefault(t["date"], []).append({"code": t["code"], "name": t["name"], "reason": "実際の売り"})
    if px is None:
        codes = {c for d in days for c, x in ctx[d]["ind"].items() if grade(x)} | set(state["holdings"])
        px = fetch_prices(sorted(codes))
    prev = max(h["date"] for h in hist if h["date"] < START)
    state["last_closes"] = {c: px[c][prev]["c"] for c in state["holdings"]}
    args = (state, days, ctx, px, names, sectors, fixed)
    base = run_once(random.Random(0), *args, buy=False)
    runs = [run_once(random.Random(i), *args) for i in range(trials)]
    ends = [r["hist"][-1] for r in runs]
    actual = [int(h["total"]) for h in hist if h["date"] in days]
    bench = [int(h["benchmark_value"]) for h in hist]
    i0 = next(i for i, h in enumerate(hist) if h["date"] == prev)
    i1 = next(i for i, h in enumerate(hist) if h["date"] == days[-1])
    start_total = int(hist[i0]["total"])
    return {"from": days[0], "asof": days[-1], "trials": trials, "days": len(days),
            "days_can_buy": sum(1 for d in days if ctx[d]["limits"]["n"]),
            "start_total": start_total, "actual": actual[-1], "check_no_buy": base["hist"][-1],
            "median": int(statistics.median(ends)), "low": _q(ends, 0.10), "high": _q(ends, 0.90),
            "worst": min(ends), "best": max(ends),
            "beat_actual": round(sum(e > actual[-1] for e in ends) / trials, 3),
            "beat_nikkei": round(sum(e / start_total > bench[i1] / bench[i0] for e in ends) / trials, 3),
            "nikkei_ret": round((bench[i1] / bench[i0] - 1) * 100, 2),
            "bought_median": statistics.median(r["bought"] for r in runs),
            "cash_ratio_median": round(statistics.median(r["cash"] / r["hist"][-1] for r in runs), 3)}


def load(root: Path) -> dict | None:
    try:
        return json.loads((Path(root) / "data" / "whatif" / "summary.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def site_section(s: dict | None) -> str:
    if not s:
        return ""
    ret = lambda v: (v / s["start_total"] - 1) * 100

    def row(label, v):
        r = ret(v)
        return (f"<tr><td>{label}</td><td>{v:,}円</td>"
                f"<td class='{'up' if r >= 0 else 'down'}'>{r:+.2f}%</td></tr>")
    md = lambda d: f"{int(d[5:7])}/{int(d[8:10])}"
    return ("<section class='card'><h2>もしもの試算（今の決まりで売買していたら）</h2>"
            f"<p class='summary'>買いが止まっていた {md(s['from'])}〜{md(s['asof'])} に、12/20に直した決まりで買っていた場合の計算です。"
            "<b>実際の記録ではなく、上の成績には入っていません。</b></p>"
            "<div class='scroll'><table><tr><th>筋書き</th><th>総資産</th><th>この間の増減</th></tr>"
            + row("実際（買いなし）", s["actual"]) + row("試算：真ん中の成績", s["median"])
            + row("試算：悪いほうから1割目", s["low"]) + row("試算：良いほうから1割目", s["high"])
            + "</table></div><p class='sub' style='margin:8px 0 0'>"
            f"同じ間の日経平均は {s['nikkei_ret']:+.2f}%。その朝の数字で条件を満たした株からくじ引きで選ぶ計算を {s['trials']:,} 通り行い、"
            f"実際より良かったのは {s['beat_actual']:.0%}、日経平均に勝ったのは {s['beat_nikkei']:.0%} でした。"
            f"買った回数は真ん中で {s['bought_median']:.0f} 回。ニュースの確認は再現できないため入っておらず、手数料と税も引いていません。</p></section>")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--trials", type=int, default=2000)
    ap.add_argument("--root", default=".")
    a = ap.parse_args()
    s = build(Path(a.root), a.trials)
    if s["check_no_buy"] != s["actual"]:
        print(f"注意：買いなしの計算 {s['check_no_buy']:,}円 が実際の記録 {s['actual']:,}円 と一致しません")
    p = Path(a.root) / "data" / "whatif"
    p.mkdir(parents=True, exist_ok=True)
    (p / "summary.json").write_text(json.dumps(s, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(s, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
