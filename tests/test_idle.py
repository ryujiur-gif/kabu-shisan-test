"""使っていないお金で日経平均を持つ試算（2026-12-20）。"""
import pytest

from kabu.idle import max_drop, simulate, site_section, summarize


def row(d, total, cash, n):
    return {"date": d, "total": str(total), "cash": str(cash), "nikkei_close": str(n), "benchmark_value": "1000000"}


HIST = [row("2026-11-09", 1_000_000, 800_000, 50000), row("2026-11-10", 1_010_000, 600_000, 55000),
        row("2026-11-11", 1_010_000, 600_000, 49500)]


def test_simulate_uses_previous_day_cash():
    assert simulate(HIST, 0.0) == [1_000_000, 1_010_000, 1_010_000]
    # +10% × 80万円の半分 = +4万円、−10% × 60万円の半分 = −3万円
    assert simulate(HIST, 0.5) == pytest.approx([1_000_000, 1_050_000, 1_020_000])


def test_summary_and_drop():
    assert max_drop([990_000, 1_100_000, 990_000]) == pytest.approx(-10.0)
    rows = summarize(HIST)["rows"]
    assert rows[0]["total"] == 1_010_000 and rows[0]["if_fall"] == 0 and rows[2]["if_fall"] == -60_000
    assert summarize(HIST[:1]) is None and site_section([]) == ""
    assert "実際の記録ではなく" in site_section(HIST)
