#!/usr/bin/env python3
"""INVESTOR — Automated Trading engine (Milestone 1 foundation).

PURE strategy evaluation + risk/sizing + paper-trading simulation. This module
is deliberately **independent** of the weekly 9/21·21/50 strategy, the stock
recommendation / predictive-outlook / multi-indicator / commodity engines, and
every protected file (engine.py, quality.py, valuation.py, holdings.py,
fundamentals.json, intel/*). It touches none of them.

It reuses only pure math helpers from ``intel.indicators`` (EMA/RSI/MACD/
Bollinger/ADX/ATR/OBV) and adds VWAP + Supertrend here. It performs NO I/O: the
caller fetches candles (reusing the existing feed) and passes ``bars`` in, so
this file is trivially unit-testable with synthetic data and never fabricates a
single candle.

Flow (per the milestone architecture):
    Market Data -> Candle Builder -> [Strategy Engine -> Risk Engine] -> paper
The live Order Manager + Broker Adapter are NOT implemented here (next
milestone). Nothing in this module can place a real order.

Data honesty:
  * Intraday candles are the same ~15-min-delayed feed the rest of the app uses.
  * 3-minute candles are NOT offered by the feed; the server rejects that
    timeframe with a clear ``data_unavailable`` status — we never synthesize it.
  * Options have no premium/greeks feed, so options strategies are sized and
    risk-checked (lot-size rejection) but NOT paper-executed; they return a
    ``data_unavailable`` execution status instead of fake fills.
"""
from __future__ import annotations

import math

from intel import indicators as ind

# ---------------------------------------------------------------------------
# Indicators not in intel.indicators — added here so the shared stock engine is
# never touched. Both operate on the same bar/close shapes.
# ---------------------------------------------------------------------------

def vwap(bars):
    """Rolling VWAP series. For intraday bars this is the standard anchored
    (cumulative) VWAP; it is a reasonable rolling reference on higher
    timeframes too. Returns a latest-aligned list (None until the first bar)."""
    out = [None] * len(bars)
    cum_pv = 0.0
    cum_v = 0.0
    for i, b in enumerate(bars):
        h, l, c, v = b.get("high"), b.get("low"), b.get("close"), b.get("volume") or 0
        if None in (h, l, c):
            out[i] = out[i - 1] if i else None
            continue
        tp = (h + l + c) / 3.0
        cum_pv += tp * v
        cum_v += v
        out[i] = (cum_pv / cum_v) if cum_v > 0 else c
    return out


def supertrend(bars, period=10, mult=3.0):
    """Supertrend (ATR bands). Returns (line, direction) latest-aligned lists;
    direction is +1 (uptrend) / -1 (downtrend) / None (not seeded)."""
    n = len(bars)
    atr = ind.atr(bars, period)
    line = [None] * n
    direction = [None] * n
    final_up = [None] * n
    final_dn = [None] * n
    prev_dir = None
    for i in range(n):
        h, l, c = bars[i].get("high"), bars[i].get("low"), bars[i].get("close")
        if atr[i] is None or None in (h, l, c):
            continue
        mid = (h + l) / 2.0
        basic_up = mid + mult * atr[i]
        basic_dn = mid - mult * atr[i]
        pc = bars[i - 1].get("close") if i else None
        # final upper band
        if final_up[i - 1] is None or pc is None:
            final_up[i] = basic_up
        else:
            final_up[i] = basic_up if (basic_up < final_up[i - 1] or pc > final_up[i - 1]) else final_up[i - 1]
        # final lower band
        if final_dn[i - 1] is None or pc is None:
            final_dn[i] = basic_dn
        else:
            final_dn[i] = basic_dn if (basic_dn > final_dn[i - 1] or pc < final_dn[i - 1]) else final_dn[i - 1]
        # trend direction
        if prev_dir is None:
            prev_dir = 1 if c >= final_dn[i] else -1
        elif prev_dir == 1:
            prev_dir = -1 if c < final_dn[i] else 1
        else:
            prev_dir = 1 if c > final_up[i] else -1
        direction[i] = prev_dir
        line[i] = final_dn[i] if prev_dir == 1 else final_up[i]
    return line, direction


# ---------------------------------------------------------------------------
# Field resolver — turns a strategy "field" name into a per-bar series. This is
# the whole vocabulary the Strategy Builder can reference; everything is derived
# from the supplied bars, nothing is external.
# ---------------------------------------------------------------------------

class Context:
    """Lazily computes & caches indicator series for one (bars, config) run."""

    def __init__(self, bars, cfg):
        self.bars = bars
        self.cfg = cfg or {}
        self.closes = [b.get("close") for b in bars]
        self.highs = [b.get("high") for b in bars]
        self.lows = [b.get("low") for b in bars]
        self.vols = [b.get("volume") or 0 for b in bars]
        self._cache = {}

    def _cfg(self, name, key, default):
        return ((self.cfg.get(name) or {}).get(key, default))

    def series(self, field):
        """Resolve a field name to a latest-aligned list of values (or None)."""
        if field in self._cache:
            return self._cache[field]
        s = self._compute(field)
        self._cache[field] = s
        return s

    def _compute(self, field):
        f = field.lower()
        n = len(self.bars)
        if f in ("price", "close", "price.close"):
            return self.closes
        if f in ("price.open", "open"):
            return [b.get("open") for b in self.bars]
        if f in ("price.high", "high"):
            return self.highs
        if f in ("price.low", "low"):
            return self.lows
        if f in ("volume", "vol"):
            return self.vols
        if f in ("volume.sma", "volume.sma20", "vol.avg"):
            p = int(self._cfg("volume", "period", 20))
            return ind.sma([float(v) for v in self.vols], p)
        if f.startswith("ema"):
            # ema.9 / ema.21 / ema.50 (period after the dot, else config)
            period = _after_dot_int(f) or int(self._cfg("ema", "period", 21))
            return ind.ema(self.closes, period)
        if f == "rsi":
            return ind.rsi(self.closes, int(self._cfg("rsi", "period", 14)))
        if f.startswith("macd"):
            fast = int(self._cfg("macd", "fast", 12))
            slow = int(self._cfg("macd", "slow", 26))
            sig = int(self._cfg("macd", "signal", 9))
            line, signal, hist = ind.macd(self.closes, fast, slow, sig)
            if f in ("macd", "macd.line"):
                return line
            if f == "macd.signal":
                return signal
            if f == "macd.hist":
                return hist
            return line
        if f.startswith("bb") or f.startswith("bollinger"):
            period = int(self._cfg("bollinger", "period", 20))
            mult = float(self._cfg("bollinger", "stddev", self._cfg("bollinger", "mult", 2.0)))
            mid, up, lo, pb, bw = ind.bollinger(self.closes, period, mult)
            if f.endswith("upper") or f.endswith("up"):
                return up
            if f.endswith("lower") or f.endswith("lo"):
                return lo
            if f.endswith("pctb") or f.endswith("%b"):
                return pb
            if f.endswith("bandwidth") or f.endswith("bw"):
                return bw
            return mid
        if f == "vwap":
            return vwap(self.bars)
        if f.startswith("supertrend") or f.startswith("st"):
            period = int(self._cfg("supertrend", "period", 10))
            mult = float(self._cfg("supertrend", "mult", 3.0))
            line, direction = supertrend(self.bars, period, mult)
            if f.endswith("dir") or f.endswith("direction"):
                return direction
            return line
        if f == "adx":
            a, _p, _m = ind.adx(self.bars, int(self._cfg("adx", "period", 14)))
            return a
        if f == "atr":
            return ind.atr(self.bars, int(self._cfg("atr", "period", 14)))
        # Unknown field -> all-None so a condition referencing it never fires.
        return [None] * n


def _after_dot_int(field):
    if "." in field:
        tail = field.rsplit(".", 1)[1]
        if tail.isdigit():
            return int(tail)
    return None


# ---------------------------------------------------------------------------
# Condition evaluation
# ---------------------------------------------------------------------------

_OPS = {"gt", "lt", "gte", "lte", "cross_above", "cross_below", "eq"}


def _rhs(cond, ctx, i):
    """Right-hand value of a condition at bar i: a literal `value`, or another
    field's current value (`field2`)."""
    if cond.get("field2"):
        return ctx.series(cond["field2"])[i]
    v = cond.get("value")
    try:
        return float(v) if v is not None else None
    except (TypeError, ValueError):
        return None


def _eval_condition(cond, ctx, i):
    """True/False for one condition at bar i. Cross ops need bar i-1."""
    op = (cond.get("op") or "gt").lower()
    left_s = ctx.series(cond.get("field") or "close")
    lv = left_s[i]
    rv = _rhs(cond, ctx, i)
    if lv is None or rv is None:
        return False
    if op == "gt":
        return lv > rv
    if op == "lt":
        return lv < rv
    if op == "gte":
        return lv >= rv
    if op == "lte":
        return lv <= rv
    if op == "eq":
        return abs(lv - rv) < 1e-9
    if op in ("cross_above", "cross_below"):
        if i == 0:
            return False
        lp = left_s[i - 1]
        if cond.get("field2"):
            rp = ctx.series(cond["field2"])[i - 1]
        else:
            rp = rv  # constant threshold
        if lp is None or rp is None:
            return False
        if op == "cross_above":
            return lp <= rp and lv > rv
        return lp >= rp and lv < rv
    return False


def evaluate(logic, conditions, ctx, i):
    """Evaluate a condition group (AND/OR) at bar i. Returns (bool, [met names]).
    An empty condition list is treated as 'no signal' (False)."""
    if not conditions:
        return False, []
    results = [(c, _eval_condition(c, ctx, i)) for c in conditions]
    met = [_describe(c) for c, r in results if r]
    if (logic or "AND").upper() == "OR":
        return any(r for _c, r in results), met
    return all(r for _c, r in results), met


def _describe(cond):
    op = {"gt": ">", "lt": "<", "gte": "≥", "lte": "≤", "eq": "=",
          "cross_above": "crosses above", "cross_below": "crosses below"}.get(
        (cond.get("op") or "").lower(), cond.get("op") or "?")
    rhs = cond.get("field2") or cond.get("value")
    return "%s %s %s" % (cond.get("field"), op, rhs)


# ---------------------------------------------------------------------------
# Risk engine — position sizing + hard limits
# ---------------------------------------------------------------------------

DEFAULT_RISK = {
    "capital": 10000.0,          # ₹ initial capital allocation
    "risk_per_trade_pct": 1.0,   # % of capital risked per trade (₹100 on 10k)
    "max_concurrent_risk": 200.0,
    "max_daily_loss": 200.0,
    "max_open_positions": 2,
    "max_trades_per_day": 5,
}


def size_position(entry, stop, risk, instrument, lot_size=None, premium=None):
    """Compute quantity from the stop-loss distance and the per-trade risk budget.

    Returns a dict: {qty, risk_rupees, rejected, reason, cost}. For options the
    unit is LOTS: if one lot's premium risk already exceeds the budget we REJECT
    the trade rather than widening risk (per the milestone rule). Never raises.
    """
    capital = float(risk.get("capital", DEFAULT_RISK["capital"]))
    risk_pct = float(risk.get("risk_per_trade_pct", DEFAULT_RISK["risk_per_trade_pct"]))
    budget = capital * risk_pct / 100.0
    out = {"qty": 0, "lots": 0, "risk_rupees": 0.0, "cost": 0.0,
           "rejected": False, "reason": None, "budget": round(budget, 2)}
    if entry is None or entry <= 0:
        out.update(rejected=True, reason="No valid entry price.")
        return out
    itype = (instrument or {}).get("type", "equity")

    if itype in ("index_option", "stock_option"):
        ls = lot_size or (instrument or {}).get("lot_size")
        if not ls or ls <= 0:
            out.update(rejected=True, reason="No lot size on file for this option — cannot size safely.")
            return out
        # Premium risk per lot: if a stop (as a premium level) is given use the
        # distance, else assume the whole premium is at risk (conservative).
        prem = premium if premium is not None else (instrument or {}).get("premium")
        if prem is None or prem <= 0:
            out.update(rejected=True, reason="No option premium available on the free feed — options are not paper-executed in this milestone.",
                       data_unavailable=True)
            return out
        per_unit_risk = abs(prem - stop) if (stop is not None and stop > 0) else prem
        risk_one_lot = per_unit_risk * ls
        if risk_one_lot > budget:
            out.update(rejected=True,
                       reason="One lot risks ₹%.0f, over the ₹%.0f per-trade budget — rejected (risk not increased)." % (risk_one_lot, budget))
            return out
        lots = max(1, int(budget // risk_one_lot))
        out.update(lots=lots, qty=lots * ls, risk_rupees=round(risk_one_lot * lots, 2),
                   cost=round(prem * ls * lots, 2))
        return out

    # Equity
    if stop is None or stop <= 0 or abs(entry - stop) < 1e-9:
        out.update(rejected=True, reason="Stop-loss is missing or equal to entry — cannot size from risk.")
        return out
    per_share_risk = abs(entry - stop)
    qty = int(budget // per_share_risk)
    if qty < 1:
        out.update(rejected=True,
                   reason="Even 1 share risks ₹%.2f, over the ₹%.0f per-trade budget." % (per_share_risk, budget))
        return out
    cost = qty * entry
    # Can't deploy more than the whole capital on one position.
    if cost > capital:
        qty = int(capital // entry)
        if qty < 1:
            out.update(rejected=True, reason="One share (₹%.2f) exceeds total capital ₹%.0f." % (entry, capital))
            return out
        cost = qty * entry
    out.update(qty=qty, risk_rupees=round(per_share_risk * qty, 2), cost=round(cost, 2))
    return out


# ---------------------------------------------------------------------------
# Stop / target / trailing helpers
# ---------------------------------------------------------------------------

def _stop_price(entry, cfg, atr_val):
    if not cfg:
        return None
    t = (cfg.get("type") or "percent").lower()
    v = float(cfg.get("value", 0) or 0)
    if t == "percent":
        return entry * (1 - v / 100.0)
    if t == "atr" and atr_val:
        return entry - v * atr_val
    if t == "price":
        return v
    return None


def _target_price(entry, stop, cfg):
    if not cfg:
        return None
    t = (cfg.get("type") or "percent").lower()
    v = float(cfg.get("value", 0) or 0)
    if t == "percent":
        return entry * (1 + v / 100.0)
    if t == "rr" and stop is not None:
        return entry + v * abs(entry - stop)
    if t == "price":
        return v
    return None


# ---------------------------------------------------------------------------
# Paper-trading simulation (long-only equity in this milestone)
# ---------------------------------------------------------------------------

def simulate(strategy, bars, risk=None, costs=None):
    """Walk the supplied candles bar by bar, applying the strategy's entry/exit
    conditions + risk rules, and return a full paper-trading result with the
    REASON recorded for every entry and exit (and every rejection).

    Long-only, one position at a time per strategy (concurrency across
    strategies is enforced by the caller/UI against the shared risk limits).
    Returns a plain dict (JSON-serialisable). Never raises on bad data — it
    reports a data status instead.
    """
    risk = {**DEFAULT_RISK, **(risk or {})}
    costs = costs or {}
    instrument = strategy.get("instrument") or {"type": "equity"}
    itype = instrument.get("type", "equity")

    result = {
        "strategy_id": strategy.get("id"),
        "strategy_name": strategy.get("name"),
        "symbol": instrument.get("symbol"),
        "timeframe": strategy.get("timeframe"),
        "data_status": "ok",
        "trades": [], "rejections": [], "open_position": None,
        "bars_evaluated": 0,
        "realised_pnl": 0.0, "unrealised_pnl": 0.0,
        "stats": {},
    }

    if itype in ("index_option", "stock_option"):
        # No option premium feed -> we do NOT fabricate fills. We still run the
        # risk sizing so the Risk tab can show lot-size rejection, but execution
        # is honestly marked unavailable.
        result["data_status"] = "data_unavailable"
        result["data_note"] = ("Options have no premium/greeks feed on the free data source, "
                               "so option strategies are sized & risk-checked but not paper-executed "
                               "in this milestone.")
        return result

    bars = [b for b in (bars or []) if b.get("close") is not None]
    if len(bars) < 30:
        result["data_status"] = "data_unavailable"
        result["data_note"] = "Not enough candle data available for this symbol/timeframe to evaluate the strategy."
        return result

    ctx = Context(bars, strategy.get("indicators"))
    atr_series = ind.atr(bars, 14)
    entry_cfg = strategy.get("entry") or {}
    exit_cfg = strategy.get("exit") or {}
    sl_cfg = strategy.get("stop_loss")
    tgt_cfg = strategy.get("target")
    trail_cfg = strategy.get("trailing") or {}
    max_hold = int(strategy.get("max_hold_bars") or 0)
    max_trades_day = int(strategy.get("max_trades_per_day")
                         or risk.get("max_trades_per_day") or 0)

    brokerage_pct = float(costs.get("brokerage_pct", 0) or 0)
    slippage_pct = float(costs.get("slippage_pct", 0) or 0)

    pos = None
    trades = []
    rejections = []
    day_count = {}
    peak = 0.0
    max_dd = 0.0
    realised = 0.0

    def _day(bar):
        return str(bar.get("time", ""))[:10]

    for i in range(len(bars)):
        bar = bars[i]
        price = bar["close"]

        if pos is not None:
            # ---- manage the open position: trailing, stop, target, exit cond ----
            if trail_cfg.get("on"):
                t = (trail_cfg.get("type") or "percent").lower()
                v = float(trail_cfg.get("value", 0) or 0)
                if t == "percent":
                    new_stop = price * (1 - v / 100.0)
                elif t == "atr" and atr_series[i]:
                    new_stop = price - v * atr_series[i]
                else:
                    new_stop = None
                if new_stop is not None and (pos["stop"] is None or new_stop > pos["stop"]):
                    pos["stop"] = new_stop

            exit_price = None
            reason = None
            if pos["stop"] is not None and bar["low"] <= pos["stop"]:
                exit_price, reason = pos["stop"], "Stop-loss hit"
            elif pos["target"] is not None and bar["high"] >= pos["target"]:
                exit_price, reason = pos["target"], "Target hit"
            else:
                ok, met = evaluate(exit_cfg.get("logic"), exit_cfg.get("conditions"), ctx, i)
                if ok:
                    exit_price, reason = price, "Exit condition: " + (", ".join(met) or "met")
                elif max_hold and (i - pos["bar_index"]) >= max_hold:
                    exit_price, reason = price, "Max holding duration reached"

            if exit_price is not None:
                gross = (exit_price - pos["entry"]) * pos["qty"]
                fees = (pos["entry"] + exit_price) * pos["qty"] * (brokerage_pct + slippage_pct) / 100.0
                net = gross - fees
                realised += net
                trades.append({
                    "symbol": instrument.get("symbol"), "side": "LONG",
                    "qty": pos["qty"], "entry": round(pos["entry"], 2),
                    "entry_time": pos["entry_time"], "entry_reason": pos["entry_reason"],
                    "exit": round(exit_price, 2), "exit_time": bar.get("time"),
                    "exit_reason": reason,
                    "stop": round(pos["stop"], 2) if pos["stop"] else None,
                    "target": round(pos["target"], 2) if pos["target"] else None,
                    "gross_pnl": round(gross, 2), "fees": round(fees, 2),
                    "pnl": round(net, 2),
                    "pnl_pct": round((exit_price / pos["entry"] - 1) * 100, 2),
                    "bars_held": i - pos["bar_index"],
                })
                realised_round = round(realised, 2)
                peak = max(peak, realised_round)
                max_dd = min(max_dd, realised_round - peak)
                pos = None
                continue

        if pos is None:
            # ---- look for an entry ----
            ok, met = evaluate(entry_cfg.get("logic"), entry_cfg.get("conditions"), ctx, i)
            if not ok:
                continue
            d = _day(bar)
            if max_trades_day and day_count.get(d, 0) >= max_trades_day:
                rejections.append({"time": bar.get("time"), "price": round(price, 2),
                                   "reason": "Max trades/day (%d) already reached." % max_trades_day})
                continue
            stop = _stop_price(price, sl_cfg, atr_series[i])
            target = _target_price(price, stop, tgt_cfg)
            sz = size_position(price, stop, risk, instrument)
            if sz["rejected"]:
                rejections.append({"time": bar.get("time"), "price": round(price, 2),
                                   "reason": sz["reason"]})
                continue
            day_count[d] = day_count.get(d, 0) + 1
            pos = {"entry": price, "qty": sz["qty"], "stop": stop, "target": target,
                   "bar_index": i, "entry_time": bar.get("time"),
                   "entry_reason": "Entry condition: " + (", ".join(met) or "met")
                                   + " · size %d @ ₹%.2f (risk ₹%.0f)" % (sz["qty"], price, sz["risk_rupees"])}

    result["bars_evaluated"] = len(bars)
    result["trades"] = trades
    result["rejections"] = rejections[-50:]
    result["realised_pnl"] = round(realised, 2)

    # Open position (unrealised) at the last candle.
    if pos is not None:
        last = bars[-1]["close"]
        unreal = (last - pos["entry"]) * pos["qty"]
        result["unrealised_pnl"] = round(unreal, 2)
        result["open_position"] = {
            "symbol": instrument.get("symbol"), "side": "LONG", "qty": pos["qty"],
            "entry": round(pos["entry"], 2), "entry_time": pos["entry_time"],
            "entry_reason": pos["entry_reason"], "last": round(last, 2),
            "stop": round(pos["stop"], 2) if pos["stop"] else None,
            "target": round(pos["target"], 2) if pos["target"] else None,
            "unrealised_pnl": round(unreal, 2),
            "unrealised_pct": round((last / pos["entry"] - 1) * 100, 2),
        }

    result["stats"] = _stats(trades, realised, max_dd)
    return result


def _stats(trades, realised, max_dd):
    n = len(trades)
    wins = [t for t in trades if t["pnl"] > 0]
    losses = [t for t in trades if t["pnl"] <= 0]
    gross_win = sum(t["pnl"] for t in wins)
    gross_loss = -sum(t["pnl"] for t in losses)
    return {
        "trades": n,
        "wins": len(wins), "losses": len(losses),
        "win_rate": round(len(wins) / n * 100, 1) if n else None,
        "avg_win": round(gross_win / len(wins), 2) if wins else None,
        "avg_loss": round(gross_loss / len(losses), 2) if losses else None,
        "profit_factor": round(gross_win / gross_loss, 2) if gross_loss > 0 else (None if not wins else float("inf")),
        "realised_pnl": round(realised, 2),
        "max_drawdown": round(max_dd, 2),
    }


# ---------------------------------------------------------------------------
# Public entry point used by the server route.
# ---------------------------------------------------------------------------

def backtest(strategy, bars, risk=None, costs=None):
    """Thin wrapper so the server has one call. Validates minimally and never
    raises — returns a result dict with a data_status the UI can render."""
    try:
        return simulate(strategy, bars, risk, costs)
    except Exception as exc:  # noqa: BLE001 — never break the request path
        return {"data_status": "error", "data_note": "Evaluation error: %s" % exc,
                "trades": [], "rejections": [], "open_position": None,
                "realised_pnl": 0.0, "unrealised_pnl": 0.0, "stats": {}}
