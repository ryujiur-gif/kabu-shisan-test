"""メール文面と成績ページ（docs/index.html）の生成。"""
import html as H
import json
from datetime import date

from kabu.ledger import RATIOS, START_CASH, after_tax, amount_for, funds, sell_shares
from kabu.picks import OUTLOOK_WORDS

_TAG_CLASS = {"買": "up", "売": "down"}

NOTE = "※試験運用です。投資判断はご自身の責任で行ってください。"


def _yen(n) -> str:
    return f"{int(n):,}円"


def _signed(n) -> str:
    return f"{'+' if n >= 0 else '-'}{abs(int(n)):,}円"


def _pct(n) -> str:
    return f"{'+' if n >= 0 else '-'}{abs(n):.2f}%"


def _man(n) -> str:
    return f"{n // 10000}万円"


def trade_line(t: dict) -> str:
    """約定結果の1行（売買・配当・分割・見送り）。"""
    if t["side"] == "配当":
        return f"・配当 {t['name']} {int(t['shares']):,}株 × {float(t['price']):g}円（+{int(t['amount']):,}円を入金）"
    if t["side"] == "分割":
        return f"・分割 {t['name']}：{t.get('reason', '')}"
    if t["status"] == "約定":
        return f"・{t['side']} {t['name']} {int(t['shares']):,}株 @{float(t['price']):,.1f}円（{_yen(t['amount'])}）"
    why = str(t.get("reason", ""))
    extra = f"（{why.split('。')[0]}）" if why.startswith("始値が") else ""
    return f"・{t['side']} {t['name']}：{t['status']}{extra}"


def sell_word(s: dict, state: dict) -> str:
    h = state.get("holdings", {}).get(s["code"])
    if s.get("portion") == "半分" and h:
        return f"半分売却（{h['shares']:,}株のうち {sell_shares(h['shares'], '半分'):,}株）"
    return "全株売却"


def after_tax_line(total: int, trades: list | None, fee_rate) -> str:
    a = after_tax(int(total), trades or [], fee_rate)
    fee = f"手数料 {a['fees']:,}円・" if fee_rate else ""
    return f"手数料・税引き後の概算（いま全部売った場合）：{_yen(a['net'])}（{fee}税 {a['tax']:,}円）"


def build_email(order, state, history_rows, last_trades, site_url, market=None, notices=None, gap=None,
                review=None, cautions=None, all_trades=None, fee_rate: float = 0.0, lots=None,
                trend=None, indicators=None, lot: int = 1) -> dict:
    d = date.fromisoformat(order["date"])
    buys = "・".join(b["name"] for b in order["buys"]) or "なし"
    sells = "・".join(s["name"] for s in order["sells"]) or "なし"
    subject = f"【株予想】{d.month}/{d.day} 買い：{buys}／売り：{sells}"

    L = [f"■ 本日（{d.month}/{d.day}）の予想", ""]
    if notices:
        L += [f"※{n}" for n in notices] + [""]
    if str(order.get("plain", "")).strip():
        L += ["【ひとことで言うと】", order["plain"].strip(), ""]
    L += ["【市況】", order["summary"].strip(), ""]
    if market:
        L.append("【主要指標（前日終値）】")
        for m in market:
            if m.get("close") is None:
                L.append(f"・{m['label']} 取得できず")
            else:
                chg = "" if m.get("chg") is None else f"（{'+' if m['chg'] >= 0 else ''}{m['chg']:.2f}%）"
                L.append(f"・{m['label']} {m['close']:,.2f}{chg}")
        if gap:
            L.append(f"・寄り付きの目安：日経先物は前日の日経平均終値より {gap['gap']:+.2f}%")
        L.append("")
    f = funds(state)
    if f["total"] > 0:
        L += ["【資金状況（前日終値）】",
              f"総資産 {_yen(f['total'])}　現金 {_yen(f['cash'])}（{f['cash_ratio']:.0%}）　株式 {_yen(f['stock_value'])}"]
        if trend:
            from kabu.ledger import WEAK_STOCK_CAP
            if trend.get("above") is False:
                L.append(f"地合い：日経平均は25日線より下（{trend['dev']:+.2f}%）→ 株は総資産の{trend.get('cap', WEAK_STOCK_CAP):.0%}まで・新しい買いは期待度「高」「中」のみ")
            else:
                L.append(f"地合い：日経平均は25日線より上（{trend['dev']:+.2f}%）→ 上限なし")
        L.append("")
    L.append("【買い】")
    for b in order["buys"]:
        budget = amount_for(b['confidence'], f['total'])
        px = ((indicators or {}).get(b["code"]) or {}).get("close")
        plan = f"　{lot}株単位で約{int(budget // px) // lot * lot:,}株の見込み" if lot > 1 and px else ""
        L.append(f"・{b['name']}（{b['code']}）期待度：{b['confidence']}　予定額：{_yen(budget)}（総資産の{int(RATIOS[b['confidence']] * 100)}%）{plan}")
        L.append(f"　理由：{b['reason']}")
    if not order["buys"]:
        L.append("・なし（本日は買いの基準を満たす銘柄なし）")
    L += ["", "【売り】"]
    if order["sells"]:
        for s in order["sells"]:
            L.append(f"・{s['name']}（{s['code']}）{sell_word(s, state)}")
            L.append(f"　理由：{s['reason']}")
    else:
        L.append("・なし（持ち株なし）" if not state.get("holdings") else "・なし（持ち株はすべて保有を継続）")
    holds = order.get("holds") or []
    if holds:
        L += ["", "【持ち株の見通し（保有継続）】"]
        for x in holds:
            name = x.get("name") or state.get("holdings", {}).get(x["code"], {}).get("name", "")
            L.append(f"・{name}（{x['code']}）{OUTLOOK_WORDS.get(x['outlook'], x['outlook'])}")
            L.append(f"　理由：{x['reason']}")
    if cautions:
        L += ["", "【過去の傾向からの注意】"] + [f"・{c}" for c in cautions]
    if str(order.get("learned", "")).strip():
        L += ["", "【振り返りの反映】", order["learned"].strip()]
    L.append("※売買は本日の始値で成立したものとして記録します。始値が前日終値より5%以上高い買いは見送ります。"
             + (f"新しい買いは{lot}株単位です。" if lot > 1 else ""))

    L += ["", "■ 前回の約定結果"]
    if last_trades:
        L += [trade_line(t) for t in last_trades]
    else:
        L.append("・まだありません")

    L += ["", "■ 成績"]
    if history_rows:
        h = history_rows[-1]
        total, bench = int(h["total"]), int(h["benchmark_value"])
        L.append(f"総資産：{_yen(total)}（{h['date']} 終値時点）")
        L.append(f"損益：{_signed(total - START_CASH)}（{_pct((total - START_CASH) / START_CASH * 100)}）")
        L.append(f"日経平均に同額投資した場合：{_yen(bench)}（{_pct((bench - START_CASH) / START_CASH * 100)}）")
        L.append(f"日経平均との差：{_signed(total - bench)}")
        L.append(after_tax_line(total, all_trades, fee_rate))
    else:
        L.append(f"総資産：{_yen(START_CASH)}（運用開始前）")
    from kabu.review import email_lines
    L += email_lines(review)
    if state["holdings"]:
        L += ["", "【持ち株】"]
        closes = state.get("last_closes", {})
        for c, hd in state["holdings"].items():
            px = closes.get(c, hd["avg_cost"])
            pl = (px - hd["avg_cost"]) * hd["shares"]
            L.append(f"・{hd['name']}（{c}）{hd['shares']:,}株 取得{hd['avg_cost']:,.1f}→{px:,.1f}円 {_signed(pl)}")
    from kabu.lots import lines as lot_lines
    L += lot_lines(lots)
    L += ["", f"成績ページ：{site_url}（ことばの意味は、ページの下の「ことばの説明」にあります）", "", NOTE]
    return {"subject": subject, "body": "\n".join(L) + "\n"}


GLOSSARY = [
    ("日経平均", "日本を代表する大企業225社の株価をまとめた数字。「株の世界全体の調子」の目安。この試験運用は、日経平均に勝てるかで成績を見ています。"),
    ("100株単位", "日本の株は、ふつう100株をひとまとまりにして売り買いします。株価が1,000円なら、100株で10万円です。"),
    ("期待度（高・中・低）", "その銘柄がどれだけ上がりそうかの自信の度合い。高いほど多くのお金で買います（総資産の20%・10%・5%）。"),
    ("損切り", "買った値段から8%下がったら、それ以上の損を防ぐために売ること。悔しくても決まりどおり売ります。"),
    ("利益確定", "値上がりした株を売って、もうけを確定させること。"),
    ("25日線", "その株（または日経平均）の、最近25日間の値段の平均。今の値段がこれより上なら「上り調子」、下なら「下り調子」の目安。"),
    ("地合い", "株の世界全体の調子。このシステムでは、日経平均が25日線より下なら「地合いが弱い」として、株を総資産の30%までに抑えます。"),
    ("高寄り・安寄り", "朝、株の取り引きが始まったときの値段（始値）が、前の日の終わりの値段より高いのが高寄り、低いのが安寄り。"),
    ("現金比率", "持っているお金全体のうち、株にせず現金で持っている割合。"),
    ("RSI", "最近よく上がった株ほど大きくなる数字（0〜100）。70以上は「上がりすぎ」、30以下は「下がりすぎ」の目安。"),
    ("PER・PBR", "株の「割安さ」の目安。数字が小さいほど、会社のもうけや財産の割に株価が安い。"),
    ("上方修正・増配・自社株買い", "会社が「もうけの見込みを上げる」「配当を増やす」「自分の会社の株を買う」と発表すること。株価が上がるきっかけになりやすい。"),
    ("決算", "会社が3か月ごとに、もうけを発表すること。発表の前後は株価が大きく動きやすいので、直前の買いは控えます。"),
    ("リスクオン・リスクオフ", "投資家が強気（株を買いたい）なのがリスクオン、弱気（株を手放したい）なのがリスクオフ。"),
]


def glossary_section() -> str:
    """成績ページの「ことばの説明」（初心者向け）。"""
    rows = "".join(f"<div class='pick'><b>{_e(w)}</b><p>{_e(m)}</p></div>" for w, m in GLOSSARY)
    return "<section class='card'><h2>ことばの説明</h2>" + rows + "</section>"


def _e(x) -> str:
    return H.escape(str(x))


CSS = """
:root{--bg:#f7f7f4;--card:#fff;--fg:#1d1d1b;--mute:#6b6b66;--line:#e4e4de;--up:#c2410c;--down:#1d4ed8;--mine:#0f766e;--bench:#9a9a92}
@media (prefers-color-scheme:dark){:root{--bg:#151514;--card:#1f1f1d;--fg:#ececea;--mute:#9b9b95;--line:#33332f;--up:#fb923c;--down:#60a5fa;--mine:#2dd4bf;--bench:#77776f}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font-family:system-ui,"Hiragino Sans","Yu Gothic UI",sans-serif;line-height:1.6}
main{max-width:760px;margin:0 auto;padding:16px}h1{font-size:1.25rem;margin:8px 0 2px}h2{font-size:1rem;margin:0 0 10px}
.sub{color:var(--mute);font-size:.8rem;margin:0 0 16px}.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px;margin-bottom:14px}
.kpis{display:grid;grid-template-columns:repeat(3,1fr);gap:8px}.kpi small{display:block;color:var(--mute);font-size:.72rem}.kpi b{font-size:1.05rem;font-variant-numeric:tabular-nums}
.up{color:var(--up)}.down{color:var(--down)}table{width:100%;border-collapse:collapse;font-size:.82rem;font-variant-numeric:tabular-nums}
th,td{padding:6px 4px;border-bottom:1px solid var(--line);text-align:right;white-space:nowrap}th:first-child,td:first-child{text-align:left}td small{display:block;color:var(--mute);font-size:.7rem}
.scroll{overflow-x:auto}.pick{border-top:1px solid var(--line);padding:8px 0}.pick p{margin:2px 0 0;font-size:.85rem;color:var(--mute)}
.tag{display:inline-block;font-size:.72rem;font-weight:700;border:1px solid currentColor;border-radius:4px;padding:0 5px;margin-right:6px}
.summary{font-size:.9rem;margin:0 0 6px}.legend{font-size:.75rem;color:var(--mute)}.legend i{display:inline-block;width:10px;height:3px;vertical-align:middle;margin:0 4px 0 10px}
footer{color:var(--mute);font-size:.75rem;text-align:center;padding:8px 0 24px}
"""

CHART_JS = """
const css=n=>getComputedStyle(document.documentElement).getPropertyValue(n).trim();
if(window.Chart&&D.labels.length){new Chart(document.getElementById('c'),{type:'line',
data:{labels:D.labels.map(s=>s.slice(5)),datasets:[
{label:'予想どおり売買',data:D.mine,borderColor:css('--mine'),borderWidth:2,pointRadius:D.labels.length<3?3:0,tension:.2},
{label:'日経平均に同額投資',data:D.bench,borderColor:css('--bench'),borderWidth:2,borderDash:[4,3],pointRadius:D.labels.length<3?3:0,tension:.2}]},
options:{maintainAspectRatio:false,interaction:{mode:'index',intersect:false},plugins:{legend:{display:false},
tooltip:{callbacks:{label:c=>c.dataset.label+'：'+c.parsed.y.toLocaleString()+'円'}}},
scales:{x:{ticks:{color:css('--mute'),maxTicksLimit:6},grid:{display:false}},
y:{ticks:{color:css('--mute'),callback:v=>(v/10000).toFixed(0)+'万'},grid:{color:css('--line')}}}}});}
else{document.getElementById('c').parentNode.innerHTML='<p class="sub">記録がたまるとグラフが表示されます</p>';}
"""


def _pp(x) -> str:
    return "-" if x is None else f"{'+' if x >= 0 else ''}{x:.1f}%"


def _cls(x) -> str:
    return "" if x is None else ("up" if x >= 0 else "down")


def review_section(rv) -> str:
    """成績ページの「予想の振り返り」。"""
    if not rv or not rv.get("n_buys"):
        return ""
    from kabu.review import MAIN
    parts = []
    pf = rv.get("portfolio")
    if pf:
        parts.append(f"<p class='summary'>日経平均との差 <b class='{_cls(pf['diff'])}'>{pf['diff']:+.2f}ポイント</b>"
                     f"（概算の内訳：現金で持っていた分 {pf['cash_part']:+.2f}／銘柄選びの分 {pf['selection_part']:+.2f}）</p>")
    s = rv["overall"]
    if s.get("n"):
        beat = "" if s.get("beat") is None else f"・日経平均を上回った割合 {s['beat']}%"
        parts.append(f"<p class='summary'>買い予想 {s['n']}件を評価：上昇した割合 {s['win']}%{beat}・平均 {_pp(s['avg_ret'])}</p>")
    o = rv.get("outlook_stats", {}).get("全体")
    if o:
        parts.append(f"<p class='summary'>持ち株の見通しの的中率 {o['hit']}%（{o['n']}件）</p>")
    rows = []
    for b in reversed(rv["buys"][-30:]):
        if b["sell_date"]:
            r, x, when = b.get("realized"), b.get("realized_x"), f"{b['sell_date'][5:]}売却"
        elif b.get(f"r{MAIN}") is not None:
            r, x, when = b[f"r{MAIN}"], b.get(f"x{MAIN}"), f"{MAIN}日後"
        else:
            r, x, when = b.get("latest"), b.get("latest_x"), f"{b['days']}日目"
        rows.append(f"<tr><td>{_e(b['name'])}<small>{_e(b['date'][5:])} 買い・期待度{_e(b['confidence'] or '-')}</small></td>"
                    f"<td class='{_cls(r)}'>{_pp(r)}<small>{_e(when)}</small></td><td class='{_cls(x)}'>{_pp(x)}</td>"
                    f"<td>{_e(b['verdict'] if b['ret'] is not None else '評価中')}</td></tr>")
    parts.append("<div class='scroll'><table><tr><th>銘柄</th><th>騰落</th><th>日経平均との差</th><th>判定</th></tr>"
                 + "".join(rows) + "</table></div>")
    pats = rv.get("patterns") or []
    if pats:
        parts.append("<div class='pick'><b>傾向と対策</b>" + "".join(
            f"<p>【{_e(p['level'])}・{_e(p['kind'])}】{_e(p['bucket'])}（{p['n']}件・日経平均との差 {_pp(p.get('avg_x'))}）→ {_e(p['advice'])}</p>"
            for p in pats[:8]) + "</div>")
    parts.append("<p class='sub' style='margin:8px 0 0'>買った日の始値から5営業日後の終値で評価（その前に売ったら売値）。"
                 "同じ条件が5件たまるまでは「仮説」です。</p>")
    return "<section class='card'><h2>予想の振り返り</h2>" + "".join(parts) + "</section>"


def stats_section(state, history_rows, trades_rows, sectors=None, fee_rate: float = 0.0) -> str:
    """成績ページの「成績の内訳」：税引き後・最大下落幅・業種の比率・月別・銘柄別の損益。"""
    from kabu import stats
    closes = state.get("last_closes", {})
    parts = []
    if history_rows:
        total = int(history_rows[-1]["total"])
        parts.append(f"<p class='summary'>{_e(after_tax_line(total, trades_rows, fee_rate))}</p>")
        dd = stats.max_drawdown(history_rows)
        if dd:
            parts.append(f"<p class='summary'>最大下落幅：<b class='{_cls(dd['pct'])}'>{dd['pct']:.2f}%</b>"
                         f"（{_e(dd['peak_date'][5:])} の最高額から {_e(dd['date'][5:])} まで）</p>")
    f = funds(state)
    if sectors and f["weights"]:
        sw = stats.sector_weights(f["values"], sectors, f["total"])
        parts.append("<p class='summary'>業種の比率：" + "／".join(f"{_e(k)} {v:.0%}" for k, v in sw.items())
                     + f"／現金 {f['cash_ratio']:.0%}</p>")
    mon = stats.monthly(history_rows)
    if mon:
        rows = "".join(f"<tr><td>{_e(m['month'])}</td><td class='{_cls(m['mine'])}'>{m['mine']:+.2f}%</td>"
                       f"<td class='{_cls(m['bench'])}'>{m['bench']:+.2f}%</td>"
                       f"<td class='{_cls(m['mine'] - m['bench'])}'>{m['mine'] - m['bench']:+.2f}</td></tr>" for m in mon)
        parts.append("<div class='scroll'><table><tr><th>月</th><th>予想どおり売買</th><th>日経平均</th><th>差</th></tr>"
                     + rows + "</table></div>")
    ps = stats.per_stock(trades_rows, closes)
    if ps:
        rows = "".join(
            f"<tr><td>{_e(x['name'])}<small>{_e(x['code'])}・{'保有中' if x['holding'] else '売却済み'}</small></td>"
            f"<td class='{_cls(x['pl'])}'>{_signed(x['pl'])}<small>{x['pl_pct']:+.2f}%</small></td>"
            f"<td>{_signed(x['realized'])}</td><td>{_signed(x['unrealized'])}</td><td>{x['dividend']:,}円</td></tr>"
            for x in ps)
        win = sum(1 for x in ps if x["pl"] > 0)
        parts.append(f"<p class='summary' style='margin-top:10px'>銘柄別の損益（{len(ps)}銘柄中 {win}銘柄がプラス）</p>"
                     "<div class='scroll'><table><tr><th>銘柄</th><th>損益</th><th>確定</th><th>含み</th><th>配当</th></tr>"
                     + rows + "</table></div>")
    if not parts:
        return ""
    return "<section class='card'><h2>成績の内訳</h2>" + "".join(parts) + "</section>"


def build_site(state, history_rows, trades_rows, order, review=None, sectors=None, fee_rate: float = 0.0,
               lots=None, whatif=None) -> str:
    from kabu.lots import site_section as lot_section
    from kabu.whatif import site_section as whatif_section
    from kabu.idle import site_section as idle_section
    closes = state.get("last_closes", {})
    if history_rows:
        h = history_rows[-1]
        total, bench, asof = int(h["total"]), int(h["benchmark_value"]), h["date"]
    else:
        total, bench, asof = START_CASH, START_CASH, "運用開始前"
    pl = total - START_CASH
    chart = {"labels": [r["date"] for r in history_rows],
             "mine": [int(r["total"]) for r in history_rows],
             "bench": [int(r["benchmark_value"]) for r in history_rows]}

    hold = []
    for c, hd in state["holdings"].items():
        px = closes.get(c, hd["avg_cost"])
        p = (px - hd["avg_cost"]) * hd["shares"]
        hold.append(f"<tr><td>{_e(hd['name'])}<small>{_e(c)}</small></td><td>{hd['shares']:,}</td>"
                    f"<td>{hd['avg_cost']:,.1f}</td><td>{px:,.1f}</td>"
                    f"<td class='{'up' if p >= 0 else 'down'}'>{_signed(p)}</td></tr>")
    hold_rows = "".join(hold) or "<tr><td colspan='5'>持ち株はありません</td></tr>"

    trade_rows = "".join(
        f"<tr><td>{_e(t['date'][5:])}</td><td class='{_TAG_CLASS.get(t['side'], '')}'>{_e(t['side'])}</td>"
        f"<td>{_e(t['name'])}</td><td>{int(t['shares']):,}</td><td>{float(t['price']):,.1f}</td><td>{_e(t['status'])}</td></tr>"
        for t in reversed(trades_rows)) or "<tr><td colspan='6'>まだありません</td></tr>"

    picks = "<p>まだありません</p>"
    if order:
        items = [("買", b["name"], b["code"], f"期待度 {b['confidence']}", b["reason"]) for b in order["buys"]]
        items += [("売", s["name"], s["code"], sell_word(s, state), s["reason"]) for s in order["sells"]]
        items += [("保有", x.get("name", ""), x["code"], OUTLOOK_WORDS.get(x["outlook"], x["outlook"]), x["reason"])
                  for x in order.get("holds") or []]
        plain = f"<p class='summary'><b>ひとことで言うと：</b>{_e(order['plain'])}</p>" if str(order.get("plain", "")).strip() else ""
        picks = plain + f"<p class='summary'>{_e(order['summary'])}</p>" + "".join(
            f"<div class='pick'><span class='tag {_TAG_CLASS.get(k, '')}'>{k}</span>"
            f"<b>{_e(n)}</b> <small>{_e(c)}・{_e(m)}</small><p>{_e(r)}</p></div>" for k, n, c, m, r in items)

    return f"""<!doctype html>
<html lang="ja"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>株予想 成績</title>
<style>{CSS}</style></head><body><main>
<h1>株予想 試験運用の成績</h1>
<p class="sub">仮想の100万円で毎朝の予想どおりに売買した場合（{_e(asof)} 終値時点・運用開始 {_e(state['start_date'])}）</p>
<section class="card kpis">
<div class="kpi"><small>総資産</small><b>{_yen(total)}</b></div>
<div class="kpi"><small>損益</small><b class="{'up' if pl >= 0 else 'down'}">{_signed(pl)}<br>{_pct(pl / START_CASH * 100)}</b></div>
<div class="kpi"><small>日経平均との差</small><b class="{'up' if total >= bench else 'down'}">{_signed(total - bench)}</b></div>
</section>
<section class="card"><h2>資産の推移</h2>
<div class="legend"><i style="background:var(--mine)"></i>予想どおり売買<i style="background:var(--bench)"></i>日経平均に同額投資</div>
<div style="position:relative;height:240px"><canvas id="c"></canvas></div></section>
<section class="card"><h2>最新の予想（{_e(order['date'] if order else '-')}）</h2>{picks}</section>
{review_section(review)}
{stats_section(state, history_rows, trades_rows, sectors, fee_rate)}
{idle_section(history_rows)}
{whatif_section(whatif)}
{lot_section(lots)}
<section class="card"><h2>持ち株</h2><div class="scroll"><table><tr><th>銘柄</th><th>株数</th><th>取得単価</th><th>現在値</th><th>損益</th></tr>{hold_rows}</table></div>
<p class="sub" style="margin:8px 0 0">現金：{_yen(state['cash'])}</p></section>
<section class="card"><h2>取引履歴</h2><div class="scroll"><table><tr><th>日付</th><th>売買</th><th>銘柄</th><th>株数</th><th>単価</th><th>状態</th></tr>{trade_rows}</table></div></section>
{glossary_section()}
<footer>{NOTE}</footer>
</main>
<script src="https://cdnjs.cloudflare.com/ajax/libs/Chart.js/4.4.1/chart.umd.min.js"></script>
<script>const D={json.dumps(chart, ensure_ascii=False)};{CHART_JS}</script>
</body></html>
"""
