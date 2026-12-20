"""もしもの試算（2026-12-20）：本体の記録に触らず、当時の数字だけで計算する。"""
import random

from kabu.whatif import candidates, day_limits, grade, run_once, site_section

GOOD = {"close": 500.0, "rsi14": 60, "ma25_dev": 3.0, "vol_ratio": 1.0, "chg1d": 1.0}


def test_limits_follow_new_rules():
    weak, strong = {"above": False, "cap": 0.3}, {"above": True}
    a = day_limits({"mood": "中立", "imminent": ["日銀"], "trend25": weak}, 1.0)
    assert (a["n"], a["confs"], a["cap"]) == (1, ("中",), 0.3)
    b = day_limits({"mood": "中立", "imminent": [], "trend25": strong}, 1.0)
    assert (b["n"], b["confs"], b["cap"]) == (2, ("高", "中"), None)
    assert day_limits({"mood": "中立", "imminent": [], "trend25": strong}, 5.1)["n"] == 0


def test_grade_and_budget():
    assert grade(GOOD) == "中" and grade({**GOOD, "vol_ratio": 2.0}) == "高"
    assert grade({**GOOD, "rsi14": 80}) is None and grade({**GOOD, "ma25_dev": -1}) is None
    ind = {"A": GOOD, "B": {**GOOD, "close": 1500.0}}
    assert candidates(ind, ("高", "中"), 1_000_000, set()) == [("A", "中")]


def _run(closes, buy=True):
    days = ["2026-11-26", "2026-11-27", "2026-11-30"]
    lim = [{"n": 1, "confs": ("中",), "cap": 0.3, "floor": 0.3}] + [{"n": 0, "confs": ("中",), "cap": 0.3, "floor": 0.3}] * 2
    ctx = {d: {"ind": {"A": GOOD}, "limits": l} for d, l in zip(days, lim)}
    px = {"A": {"2026-11-25": {"o": 500.0, "c": 500.0}, **{d: {"o": c, "c": c} for d, c in zip(days, closes)}}}
    st = {"cash": 1_000_000, "holdings": {}, "last_closes": {}}
    return run_once(random.Random(0), st, days, ctx, px, {"A": "a"}, {"A": "x"}, {}, buy=buy), st


def test_run_buys_lots_and_stops_loss():
    r, st = _run([500.0, 450.0, 440.0])
    assert [(t["side"], t["shares"], t["price"]) for t in r["trades"]] == [("買", 200, 500.0), ("売", 200, 440.0)]
    assert r["hist"][-1] == 988_000 and st["cash"] == 1_000_000      # 元の状態は変えない
    assert _run([500.0, 450.0, 440.0], buy=False)[0]["hist"] == [1_000_000] * 3
    assert _run([530.0, 530.0, 530.0])[0]["bought"] == 0              # +6%の高い寄り付きは見送り


def test_site_section_says_not_actual():
    assert site_section(None) == ""
    s = {"from": "2026-11-26", "asof": "2026-12-18", "trials": 10, "start_total": 100, "actual": 99, "median": 98,
         "low": 95, "high": 101, "beat_actual": 0.1, "beat_nikkei": 0.0, "nikkei_ret": 6.0, "bought_median": 6}
    assert "実際の記録ではなく" in site_section(s) and "-2.00%" in site_section(s)
