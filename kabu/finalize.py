"""仕上げ：注文を検証し、メール文面(out/email.json)と成績ページ(docs/index.html)を作る。

使い方: python -m kabu.finalize [--today 2026-11-10]（省略時は日本時間の今日）
終了コード 1 のときは表示されたエラーを直して注文ファイルを書き直し、再実行する。
"""
import argparse
import json
import sys
from pathlib import Path

from kabu.picks import (check_entry_rules, check_learning, check_note_quality, check_notes, check_sell_rules,
                        load_sectors, load_universe, pattern_cautions, validate_order)
from kabu.report import build_email, build_site
from kabu.settle import trade_settings
from kabu.settle import jst_today, read_rows


def notices_for(today: str, data: Path, briefing: dict | None) -> list[str]:
    """メール本文の先頭に付ける注記（データ未準備・取得失敗・一部欠け）をプログラムで決める。"""
    out = []
    sp = data / "daily" / today / "settle.json"
    if not sp.exists():
        out.append("本日は株価データの準備が間に合わなかったため、数値データなしで判断しています。売買の確定は次回にまとめて行います")
    else:
        try:
            if json.loads(sp.read_text(encoding="utf-8")).get("status") == "price_error":
                out.append("本日は株価データの取得に失敗したため、前回分の約定・評価は次回にまとめて反映します")
        except json.JSONDecodeError:
            pass
    missing = (briefing or {}).get("missing") or []
    if missing:
        out.append("本日は株価データの一部を取得できませんでした（" + "／".join(m[:40] for m in missing[:3]) + "）")
    for h in ((briefing or {}).get("health") or [])[:3]:
        out.append("データの点検：" + h)
    return out


def _load_json(p: Path):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def run(today: str, root: Path, universe=None, check_note_files: bool = True, warn=None) -> tuple[int, list[str]]:
    root = Path(root)
    data = root / "data"
    state = json.loads((data / "state.json").read_text(encoding="utf-8"))
    order_p = data / "orders" / f"{today}.json"
    if not order_p.exists():
        return 1, [f"{order_p} がありません"]
    try:
        order = json.loads(order_p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        return 1, [f"注文ファイルが JSON として読めません: {e}"]
    sectors = load_sectors(data / "nikkei225.csv") if (data / "nikkei225.csv").exists() else None
    universe = universe if universe is not None else load_universe(data / "nikkei225.csv")
    errs = validate_order(order, state, universe, today=today, sectors=sectors)
    if not errs and check_note_files:
        errs = check_notes(order, data / "notes", today)
        if not errs:
            errs, warns = check_note_quality(order, data / "notes")
            for w in warns:
                (warn or (lambda m: None))(w)
    # 朝の資料（その日のもの）・指標・振り返り
    b = _load_json(data / "daily" / today / "briefing.json") or _load_json(root / "out" / "briefing.json")
    if not b or b.get("today") != today:
        b = None
    indicators = _load_json(data / "daily" / today / "indicators.json") if b else None
    review = _load_json(data / "review" / "review.json")
    rd = data / "review"
    journal = (rd / "journal.md").read_text(encoding="utf-8") if (rd / "journal.md").exists() else ""
    playbook = (rd / "playbook.md").read_text(encoding="utf-8") if (rd / "playbook.md").exists() else ""
    if not errs and check_note_files:
        from kabu import earnings as _earn
        cal = _earn.load(data / "earnings.csv")
        errs = check_entry_rules(order, indicators, (b or {}).get("imminent"), earnings=cal, today=today)
        errs += check_sell_rules(order, state, read_rows(data / "trades.csv"), today)
        from kabu.picks import check_lot_rules
        errs += check_lot_rules(order, state, indicators, (b or {}).get("trend25"), trade_settings(data)["lot"])
        errs += check_learning(order, review, journal, playbook)
        if len(str(order.get("plain", "")).strip()) < 20:
            errs.append("注文ファイルに plain（ひとことで言うと：専門用語を使わず、今日どうするか・なぜかを2〜3文で）を書いてください")
    if errs:
        return 1, errs
    cautions = pattern_cautions(order, indicators, review,
                                {"mood": b.get("mood"), "imminent": bool(b.get("imminent"))} if b else None)
    # 決算またぎ（期待度「低」で通した買い）と、売らない持ち株の決算直前は注意として表示する
    from datetime import date as _date
    from kabu import earnings as _earn2
    cal2 = _earn2.load(data / "earnings.csv")
    sold_all = {s["code"] for s in order["sells"] if s.get("portion", "全部") == "全部"}
    for x in order["buys"]:
        e = _earn2.near(cal2, x["code"], _date.fromisoformat(today))
        if e:
            cautions.append(f"{x['name']}（{x['code']}）は決算発表（{e}）の直前の買いです。結果しだいで大きく動きます")
    for c, h in state["holdings"].items():
        e = _earn2.near(cal2, c, _date.fromisoformat(today))
        if e and c not in sold_all:
            cautions.append(f"持ち株 {h['name']}（{c}）は決算発表（{e}）が2営業日以内です。決算をまたいで持つことになります")
    for c in cautions:
        (warn or (lambda m: None))(c)
    hist = read_rows(data / "history.csv")
    trades = read_rows(data / "trades.csv")
    last_date = max((t["date"] for t in trades), default=None)
    last = [t for t in trades if t["date"] == last_date]
    from kabu import lots as _lots
    from kabu import whatif as _whatif
    cfg_p = root / "config.json"
    cfg = json.loads(cfg_p.read_text(encoding="utf-8")) if cfg_p.exists() else {}
    site_url = cfg.get("site_url", "")
    from kabu.ledger import load_fee
    fee_rate = load_fee(cfg)
    (root / "out").mkdir(exist_ok=True)
    market, gap = (b.get("market"), b.get("gap")) if b else (None, None)
    notices = notices_for(today, data, b)
    (root / "out" / "email.json").write_text(
        json.dumps(build_email(order, state, hist, last, site_url, market=market, notices=notices, gap=gap,
                               review=review, cautions=cautions, all_trades=trades, fee_rate=fee_rate,
                               lots=_lots.load(root), trend=(b or {}).get("trend25"), indicators=indicators,
                               lot=trade_settings(data)["lot"]),
                   ensure_ascii=False, indent=2),
        encoding="utf-8")
    (root / "docs").mkdir(exist_ok=True)
    (root / "docs" / "index.html").write_text(build_site(state, hist, trades, order, review=review, sectors=sectors, fee_rate=fee_rate,
                                                        lots=_lots.load(root), whatif=_whatif.load(root)),
        encoding="utf-8")
    return 0, []


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--today", default=None)
    ap.add_argument("--root", default=".")
    a = ap.parse_args()
    code, errs = run(a.today or jst_today().isoformat(), Path(a.root), warn=lambda m: print("警告:", m))
    for e in errs:
        print("エラー:", e)
    if code == 0:
        print("OK: out/email.json と docs/index.html を作成しました")
    sys.exit(code)


if __name__ == "__main__":
    main()
