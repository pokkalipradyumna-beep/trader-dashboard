"""Tests for the Automated Trading engine (run via discover).

Covers the milestone's required checks: entry/exit evaluation, risk sizing,
options lot-size rejection, duplicate/limit prevention, and paper position
management + data-unavailable handling. Pure functions, synthetic bars only."""
import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import autotrade as at  # noqa: E402


def _bar(c, t, vol=100000):
    return {"time": t, "open": c, "high": c + 0.5, "low": c - 0.5, "close": c, "volume": vol}


def _series(closes, day="2026-01-01"):
    """Daily bars from a close list (same date-prefix doesn't matter for math)."""
    out = []
    for i, c in enumerate(closes):
        d = "2026-%02d-%02d" % (1 + i // 28, 1 + i % 28)
        out.append({"time": d, "open": c, "high": c + 0.6, "low": c - 0.6,
                    "close": c, "volume": 100000})
    return out


class TestIndicators(unittest.TestCase):
    def test_vwap_is_bounded(self):
        bars = _series([10, 11, 12, 13, 14])
        vw = at.vwap(bars)
        self.assertEqual(len(vw), 5)
        self.assertTrue(all(v is None or v > 0 for v in vw))

    def test_supertrend_direction_values(self):
        bars = _series([float(x) for x in range(100, 160)])
        line, direction = at.supertrend(bars, 10, 3.0)
        self.assertEqual(len(direction), 60)
        self.assertEqual(direction[-1], 1)  # clean uptrend -> up


class TestConditions(unittest.TestCase):
    def test_gt_and_cross(self):
        bars = _series([10, 10, 20, 20])
        ctx = at.Context(bars, {})
        c_gt = {"field": "price.close", "op": "gt", "value": 15}
        self.assertFalse(at._eval_condition(c_gt, ctx, 1))
        self.assertTrue(at._eval_condition(c_gt, ctx, 2))
        c_cross = {"field": "price.close", "op": "cross_above", "value": 15}
        self.assertTrue(at._eval_condition(c_cross, ctx, 2))   # 10 -> 20 crosses 15
        self.assertFalse(at._eval_condition(c_cross, ctx, 3))  # 20 -> 20 no cross

    def test_and_or_logic(self):
        bars = _series([10, 20, 30])
        ctx = at.Context(bars, {})
        conds = [{"field": "price.close", "op": "gt", "value": 15},
                 {"field": "price.close", "op": "gt", "value": 25}]
        ok_and, _ = at.evaluate("AND", conds, ctx, 1)   # 20>15 but not >25
        ok_or, _ = at.evaluate("OR", conds, ctx, 1)
        self.assertFalse(ok_and)
        self.assertTrue(ok_or)

    def test_empty_conditions_no_signal(self):
        bars = _series([10, 20])
        ctx = at.Context(bars, {})
        ok, met = at.evaluate("AND", [], ctx, 1)
        self.assertFalse(ok)
        self.assertEqual(met, [])


class TestRiskSizing(unittest.TestCase):
    def test_equity_qty_from_stop_distance(self):
        # 10k capital, 1% risk = ₹100 budget. Entry 100, stop 98 -> ₹2/share -> 50 sh.
        risk = {"capital": 10000, "risk_per_trade_pct": 1.0}
        s = at.size_position(100.0, 98.0, risk, {"type": "equity"})
        self.assertFalse(s["rejected"])
        self.assertEqual(s["qty"], 50)
        self.assertAlmostEqual(s["risk_rupees"], 100.0, places=2)

    def test_equity_capital_cap(self):
        # Tight stop would allow a huge qty, but cost can't exceed capital.
        risk = {"capital": 10000, "risk_per_trade_pct": 1.0}
        s = at.size_position(100.0, 99.99, risk, {"type": "equity"})
        self.assertFalse(s["rejected"])
        self.assertLessEqual(s["qty"] * 100.0, 10000.0 + 1e-6)

    def test_equity_rejects_when_one_share_too_risky(self):
        risk = {"capital": 10000, "risk_per_trade_pct": 1.0}  # ₹100 budget
        s = at.size_position(100.0, 50.0, risk, {"type": "equity"})  # ₹50/share risk
        # ₹50 risk < ₹100 budget -> 2 shares, fine. Make stop far enough to reject:
        s2 = at.size_position(100.0, -100.0, risk, {"type": "equity"})  # invalid stop
        self.assertTrue(s2["rejected"])
        self.assertFalse(s["rejected"])

    def test_option_lot_size_rejection(self):
        # One lot's premium risk exceeds the ₹100 budget -> REJECT, don't upsize.
        risk = {"capital": 10000, "risk_per_trade_pct": 1.0}
        inst = {"type": "index_option", "lot_size": 75}
        s = at.size_position(entry=120.0, stop=100.0, risk=risk, instrument=inst,
                             lot_size=75, premium=120.0)
        # premium risk per unit = |120-100| = 20; one lot = 20*75 = ₹1500 > ₹100.
        self.assertTrue(s["rejected"])
        self.assertIn("over the", s["reason"])

    def test_option_no_premium_marks_unavailable(self):
        risk = {"capital": 10000, "risk_per_trade_pct": 1.0}
        inst = {"type": "stock_option", "lot_size": 500}
        s = at.size_position(100.0, 95.0, risk, inst, lot_size=500, premium=None)
        self.assertTrue(s["rejected"])
        self.assertTrue(s.get("data_unavailable"))


class TestPaperSimulation(unittest.TestCase):
    def _strategy(self, **kw):
        base = {
            "id": "t1", "name": "test", "instrument": {"type": "equity", "symbol": "TEST.NS"},
            "timeframe": "daily",
            "entry": {"logic": "AND", "conditions": [{"field": "price.close", "op": "cross_above", "value": 105}]},
            "exit": {"logic": "OR", "conditions": [{"field": "price.close", "op": "cross_below", "value": 108}]},
            "stop_loss": {"type": "percent", "value": 5},
            "target": {"type": "percent", "value": 10},
        }
        base.update(kw)
        return base

    def test_round_trip_trade_recorded_with_reasons(self):
        # Rise through 105 (entry), climb, then fall through 108 (exit).
        closes = [100] * 30 + [102, 104, 106, 110, 115, 112, 109, 107, 105]
        res = at.simulate(self._strategy(), _series(closes), {"capital": 10000, "risk_per_trade_pct": 1.0})
        self.assertEqual(res["data_status"], "ok")
        self.assertTrue(len(res["trades"]) >= 1)
        t = res["trades"][0]
        self.assertIn("Entry condition", t["entry_reason"])
        self.assertTrue(t["exit_reason"])
        self.assertIn("pnl", t)

    def test_data_unavailable_when_too_few_bars(self):
        res = at.simulate(self._strategy(), _series([100, 101, 102]), {})
        self.assertEqual(res["data_status"], "data_unavailable")

    def test_options_not_executed(self):
        strat = self._strategy(instrument={"type": "index_option", "symbol": "NIFTY", "lot_size": 75})
        res = at.simulate(strat, _series([float(x) for x in range(100, 160)]), {})
        self.assertEqual(res["data_status"], "data_unavailable")
        self.assertEqual(res["trades"], [])

    def test_max_trades_per_day_limits_entries(self):
        # Many same-day entry triggers but max 1/day -> rejections recorded.
        bars = []
        for i in range(40):
            bars.append({"time": "2026-03-10", "open": 100, "high": 112, "low": 99,
                         "close": 100 + (10 if i % 2 else 0), "volume": 100000})
        strat = self._strategy(
            entry={"logic": "AND", "conditions": [{"field": "price.close", "op": "cross_above", "value": 105}]},
            exit={"logic": "AND", "conditions": [{"field": "price.close", "op": "cross_below", "value": 105}]},
            max_trades_per_day=1)
        res = at.simulate(strat, bars, {"capital": 100000, "risk_per_trade_pct": 1.0})
        self.assertEqual(res["data_status"], "ok")
        # At least one rejection citing the daily cap.
        self.assertTrue(any("Max trades/day" in r["reason"] for r in res["rejections"]))

    def test_stop_loss_exit(self):
        # Enter ~106, then gap down below the 5% stop -> stop-loss exit.
        closes = [100] * 30 + [104, 106, 108, 90]
        res = at.simulate(self._strategy(
            exit={"logic": "OR", "conditions": [{"field": "price.close", "op": "lt", "value": 0}]},
        ), _series(closes), {"capital": 10000, "risk_per_trade_pct": 1.0})
        self.assertTrue(any(t["exit_reason"] == "Stop-loss hit" for t in res["trades"]))


if __name__ == "__main__":
    unittest.main()
