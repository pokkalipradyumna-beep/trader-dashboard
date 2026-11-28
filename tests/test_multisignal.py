"""Tests for the multi-indicator engine (run via discover)."""
import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from intel import multisignal as ms  # noqa: E402


def trend_bars(n, start=100.0, step=0.8, vol_grow=True):
    """Clean rising series with OHLCV (monotonic — RSI saturates, so this is an
    'overbought uptrend' fixture: should be HOLD, never STRONG BUY)."""
    bars = []
    for i in range(n):
        c = start + step * i
        bars.append({"close": c, "high": c + 1, "low": c - 1, "open": c - step,
                     "volume": 100000 + (2000 * i if vol_grow else 0)})
    return bars


def realistic_uptrend(n, start=100.0, step=0.7):
    """Rising series WITH periodic pullbacks, so RSI stays moderate (~55-65) and a
    fresh breakout can occur — a realistic buy candidate."""
    import math
    bars = []
    for i in range(n):
        c = start + step * i + 4.0 * math.sin(i / 4.0)  # oscillating climb
        bars.append({"close": c, "high": c + 1.2, "low": c - 1.2, "open": c - 0.3,
                     "volume": 120000 + (i * 300)})
    return bars


def down_bars(n, start=200.0, step=0.8):
    bars = []
    for i in range(n):
        c = start - step * i
        bars.append({"close": c, "high": c + 1, "low": c - 1, "open": c + step, "volume": 100000})
    return bars


def flat_bars(n, px=100.0):
    import random
    random.seed(1)
    bars = []
    for i in range(n):
        c = px + random.uniform(-1, 1)
        bars.append({"close": c, "high": c + 1.5, "low": c - 1.5, "open": c, "volume": 100000})
    return bars


COMPLETED = {"optimization_status": "COMPLETED",
             "walk_forward": {"metrics": {"profit_factor": 1.6, "trades": 25, "win_rate": 52, "expectancy_pct": 1.2, "max_drawdown_pct": 15},
                              "reliability": {"positive_fold_frac": 0.7}},
             "best_config_overall": "ema_20_50"}
NOOPT = {"optimization_status": "INSUFFICIENT_EVIDENCE", "walk_forward": {}}
BULL = {"trend": "BULLISH"}
BEAR = {"trend": "BEARISH"}


class Gate(unittest.TestCase):
    def test_intraday_without_data_is_insufficient(self):
        r = ms.analyse("intraday", None, BULL, COMPLETED, "INSUFFICIENT", interval_ok=False)
        self.assertEqual(r["recommendation"], "INSUFFICIENT EVIDENCE")
        self.assertIn("intraday", r["reason"].lower())

    def test_too_few_bars_is_insufficient(self):
        r = ms.analyse("swing", trend_bars(30), BULL, COMPLETED)
        self.assertEqual(r["recommendation"], "INSUFFICIENT EVIDENCE")

    def test_downtrend_bearish_regime_is_sell(self):
        r = ms.analyse("swing", down_bars(260), BEAR, COMPLETED)
        self.assertEqual(r["recommendation"], "SELL")

    def _stub(self, items, monkey):
        # drive analyse() through a controlled indicator set (gate test, not fixture)
        monkey["orig"] = ms.readings
        ms.readings = lambda style, bars: {"price": 100.0, "indicators": items,
            "support": 95.0, "resistance": 110.0, "atr": 2.0, "rsi": 60.0,
            "ema_slow": 96.0, "ema_slow_period": 50}

    def test_clean_bullish_not_overbought_is_strong_buy(self):
        monkey = {}
        items = [
            {"name": "EMA 20/50", "value": 101, "stance": "bull", "interpretation": "", "group": "trend"},
            {"name": "ADX", "value": 30, "stance": "bull", "interpretation": "", "group": "trend"},
            {"name": "RSI", "value": 62, "stance": "bull", "interpretation": "", "group": "momentum"},
            {"name": "MACD", "value": 1, "stance": "bull", "interpretation": "", "group": "momentum"},
            {"name": "Donchian 20", "value": 109, "stance": "bull", "interpretation": "", "group": "breakout"},
            {"name": "OBV slope", "value": 8, "stance": "bull", "interpretation": "", "group": "volume"},
            {"name": "Relative volume", "value": 1.5, "stance": "bull", "interpretation": "", "group": "volume"},
            {"name": "Bollinger %b", "value": 0.7, "stance": "neutral", "interpretation": "", "group": "volatility"},
        ]
        self._stub(items, monkey)
        try:
            r = ms.analyse("swing", list(range(260)), BULL, COMPLETED)
        finally:
            ms.readings = monkey["orig"]
        self.assertEqual(r["recommendation"], "STRONG BUY")
        self.assertTrue(r["levels"].get("stop"))  # entry/stop computed

    def test_same_setup_overbought_is_hold(self):
        monkey = {}
        items = [
            {"name": "EMA 20/50", "value": 101, "stance": "bull", "interpretation": "", "group": "trend"},
            {"name": "RSI", "value": 78, "stance": "risk", "interpretation": "", "group": "momentum"},
            {"name": "MACD", "value": 1, "stance": "bull", "interpretation": "", "group": "momentum"},
            {"name": "Donchian 20", "value": 109, "stance": "bull", "interpretation": "", "group": "breakout"},
            {"name": "OBV slope", "value": 8, "stance": "bull", "interpretation": "", "group": "volume"},
        ]
        self._stub(items, monkey)
        try:
            r = ms.analyse("swing", list(range(260)), BULL, COMPLETED)
        finally:
            ms.readings = monkey["orig"]
        self.assertEqual(r["recommendation"], "HOLD")  # overbought blocks BUY

    def test_strong_buy_needs_reliability_via_stub(self):
        monkey = {}
        items = [
            {"name": "EMA 20/50", "value": 101, "stance": "bull", "interpretation": "", "group": "trend"},
            {"name": "ADX", "value": 30, "stance": "bull", "interpretation": "", "group": "trend"},
            {"name": "RSI", "value": 62, "stance": "bull", "interpretation": "", "group": "momentum"},
            {"name": "MACD", "value": 1, "stance": "bull", "interpretation": "", "group": "momentum"},
            {"name": "Donchian 20", "value": 109, "stance": "bull", "interpretation": "", "group": "breakout"},
            {"name": "OBV slope", "value": 8, "stance": "bull", "interpretation": "", "group": "volume"},
            {"name": "Relative volume", "value": 1.5, "stance": "bull", "interpretation": "", "group": "volume"},
        ]
        self._stub(items, monkey)
        try:
            r = ms.analyse("swing", list(range(260)), BULL, NOOPT)
        finally:
            ms.readings = monkey["orig"]
        self.assertNotEqual(r["recommendation"], "STRONG BUY")  # no reliable config

    def test_flat_is_wait_or_hold_not_buy(self):
        r = ms.analyse("swing", flat_bars(260), {"trend": "SIDEWAYS"}, COMPLETED)
        self.assertIn(r["recommendation"], ("WAIT", "HOLD"))


class Explainability(unittest.TestCase):
    def test_indicators_have_value_and_interpretation(self):
        r = ms.analyse("swing", trend_bars(260), BULL, COMPLETED)
        self.assertTrue(r["indicators"])
        for it in r["indicators"]:
            self.assertIn("name", it); self.assertIn("value", it)
            self.assertIn("interpretation", it); self.assertIn("stance", it)

    def test_factors_present_and_grouped(self):
        r = ms.analyse("swing", trend_bars(260), BULL, COMPLETED)
        groups = {f["factor"] for f in r["factors"]}
        self.assertTrue({"trend", "momentum", "breakout", "volume", "regime"} <= groups)

    def test_volatility_group_excluded_from_score(self):
        # Bollinger/Keltner/ATR live in the "volatility" group and must NOT be a
        # directional factor in the score (only context/risk).
        r = ms.analyse("swing", trend_bars(260), BULL, COMPLETED)
        score_factors = {f["factor"] for f in r["factors"]}
        self.assertNotIn("volatility", score_factors)
        # but volatility indicators still appear in the full indicator list
        self.assertTrue(any(i["group"] == "volatility" for i in r["indicators"]))

    def test_reliability_reused_from_optimize(self):
        r = ms.analyse("swing", trend_bars(260), BULL, COMPLETED)
        self.assertEqual(r["reliability"]["best_config"], "ema_20_50")
        self.assertTrue(r["reliability"]["reliable"])


class Summary(unittest.TestCase):
    def test_best_opportunities_only_buys(self):
        recs = {"A.NS": {"name": "A", "styles": {"swing": {"recommendation": "STRONG BUY", "evidence_strength": "HIGH", "net_score": 6, "supporting": [], "contradicting": []}}},
                "B.NS": {"name": "B", "styles": {"swing": {"recommendation": "WAIT", "evidence_strength": "LOW"}}}}
        ops = ms.best_opportunities(recs, "swing")
        self.assertEqual([o["symbol"] for o in ops], ["A.NS"])


if __name__ == "__main__":
    unittest.main()
