"""Multi-Indicator Opportunity Engine (independent of the TIS recommendation,
the weekly 9/21/50 strategy, the predictive outlook and the commodities engine).

Analyses MANY indicators TOGETHER for three trading styles (intraday, swing,
positional) and produces its OWN STRONG BUY / BUY / HOLD / WAIT / SELL /
INSUFFICIENT EVIDENCE call per stock per style, with a full, explainable
breakdown. Reuses intel.indicators for the shared maths; adds the few missing
indicators (Keltner, Donchian levels, Supertrend, VWAP, StochRSI, relative
volume) here so no existing module is touched.

Design principles (from the brief):
  * Indicators are grouped into FACTORS: trend, momentum, volatility-regime
    (Bollinger / Keltner / ATR-bands are CORRELATED -> collapsed into ONE factor
    so their agreement never triple-counts), breakout, volume, market regime.
  * STRONG BUY needs genuinely strong, multi-FACTOR agreement AND not overbought
    AND acceptable risk AND historically reliable config AND a supportive regime
    -- never "many greens".
  * Conflicts are surfaced, not hidden (e.g. EMA up but RSI overbought + MACD
    weakening + low volume -> WAIT, with the reason).
  * The correct interval per style is required; intraday without intraday bars
    returns INSUFFICIENT EVIDENCE rather than faking it from daily candles.
  * Every stock is accounted for; missing data -> INSUFFICIENT EVIDENCE, never
    dropped.
"""
from intel import indicators as ind

METHODOLOGY_VERSION = "multisignal-v1.0"
STYLES = ("intraday", "swing", "positional")
STYLE_LABEL = {"intraday": "Intraday", "swing": "Swing", "positional": "Positional"}
# interval each style REQUIRES; min bars for its longest lookback.
STYLE_META = {
    "intraday":   {"interval": "15m", "min_bars": 60, "ema_fast": 9, "ema_slow": 20,
                   "atr_k": 1.5, "don": 20, "horizon": "short_term"},
    "swing":      {"interval": "1d", "min_bars": 120, "ema_fast": 20, "ema_slow": 50,
                   "atr_k": 2.0, "don": 20, "horizon": "short_term"},
    "positional": {"interval": "1d", "min_bars": 220, "ema_fast": 50, "ema_slow": 200,
                   "atr_k": 3.0, "don": 55, "horizon": "swing"},
}


def _last(xs):
    for v in reversed(xs or []):
        if v is not None:
            return v
    return None


def _stoch_rsi(closes, period=14, k=3):
    r = ind.rsi(closes, period)
    vals = [x for x in r if x is not None]
    if len(vals) < period:
        return None
    window = [x for x in r[-period:] if x is not None]
    if not window:
        return None
    lo, hi = min(window), max(window)
    cur = r[-1]
    if cur is None or hi == lo:
        return None
    return round(100.0 * (cur - lo) / (hi - lo), 1)


def _supertrend(bars, period=10, mult=3.0):
    """Return ('bull'|'bear', line_value) using ATR bands; last completed bar."""
    atr = ind.atr(bars, period)
    if len(bars) < period + 2 or _last(atr) is None:
        return None, None
    close = bars[-1]["close"]
    hl2 = (bars[-1]["high"] + bars[-1]["low"]) / 2.0
    a = atr[-1]
    upper, lower = hl2 + mult * a, hl2 - mult * a
    # simple state from close vs bands (not the full recursive line; sufficient
    # as a directional vote, labelled as such)
    return ("bull" if close >= lower and close >= hl2 else "bear"), round(lower if close >= hl2 else upper, 2)


def _donchian(bars, n):
    if len(bars) < n + 1:
        return None, None, None
    hi = max(b["high"] for b in bars[-n - 1:-1])
    lo = min(b["low"] for b in bars[-n - 1:-1])
    return hi, lo, bars[-1]["close"]


def _keltner(closes, bars, period=20, mult=2.0):
    e = ind.ema(closes, period)
    atr = ind.atr(bars, period)
    if _last(e) is None or _last(atr) is None:
        return None, None, None
    mid = e[-1]
    return mid, mid + mult * atr[-1], mid - mult * atr[-1]


def _rel_volume(bars, window=20):
    vols = [b.get("volume") or 0 for b in bars]
    if len(vols) < window + 1:
        return None
    avg = sum(vols[-window - 1:-1]) / window
    if avg <= 0:
        return None
    return round(vols[-1] / avg, 2)


def _vwap(bars):
    """Rolling VWAP over the supplied (intraday) bars."""
    num = den = 0.0
    for b in bars:
        tp = (b["high"] + b["low"] + b["close"]) / 3.0
        v = b.get("volume") or 0
        num += tp * v
        den += v
    return round(num / den, 2) if den > 0 else None


def _ind(name, value, stance, interp, group):
    return {"name": name, "value": value, "stance": stance, "interpretation": interp, "group": group}


def readings(style, bars):
    """Compute the indicator readings for one style from its OWN-interval bars."""
    m = STYLE_META[style]
    closes = [b["close"] for b in bars]
    price = closes[-1]
    out = []
    # --- Trend: EMAs + Supertrend + ADX direction ---
    ef = ind.ema(closes, m["ema_fast"]); es = ind.ema(closes, m["ema_slow"])
    efv, esv = _last(ef), _last(es)
    if efv is not None and esv is not None:
        stance = "bull" if price > efv > esv else "bear" if price < efv < esv else "neutral"
        out.append(_ind("EMA %d/%d" % (m["ema_fast"], m["ema_slow"]), round(efv, 2), stance,
                        "Price %s EMA%d (%.2f) / EMA%d (%.2f)" % (
                            "above" if price > efv else "below", m["ema_fast"], efv, m["ema_slow"], esv), "trend"))
    st_dir, st_line = _supertrend(bars)
    if st_dir:
        out.append(_ind("Supertrend", st_line, st_dir, "Supertrend is %s" % st_dir, "trend"))
    adx, pdi, mdi = ind.adx(bars)
    av, pv, mv = _last(adx), _last(pdi), _last(mdi)
    if av is not None:
        if av >= 25 and pv is not None and mv is not None:
            out.append(_ind("ADX", round(av, 1), "bull" if pv > mv else "bear",
                            "ADX %.0f (strong), %s" % (av, "+DI>-DI" if pv > mv else "-DI>+DI"), "trend"))
        else:
            out.append(_ind("ADX", round(av, 1), "neutral", "ADX %.0f — weak/no clear trend" % av, "trend"))
    # --- Momentum: RSI + MACD + StochRSI ---
    rsi = _last(ind.rsi(closes))
    if rsi is not None:
        stance = "risk" if rsi >= 70 else "bull" if rsi >= 55 else "bear" if rsi <= 45 else "neutral"
        interp = "RSI %.0f — %s" % (rsi, "overbought" if rsi >= 70 else "oversold" if rsi <= 30
                                    else "positive" if rsi >= 55 else "negative" if rsi <= 45 else "neutral")
        out.append(_ind("RSI", round(rsi, 1), stance, interp, "momentum"))
    line, sig, hist = ind.macd(closes)
    hv = _last(hist)
    if hv is not None:
        out.append(_ind("MACD", round(hv, 3), "bull" if hv > 0 else "bear",
                        "MACD histogram %s (%.3f)" % ("positive" if hv > 0 else "negative", hv), "momentum"))
    sr = _stoch_rsi(closes)
    if sr is not None:
        stance = "risk" if sr >= 80 else "bull" if sr >= 55 else "bear" if sr <= 20 else "neutral"
        out.append(_ind("Stoch RSI", sr, stance, "Stoch RSI %.0f" % sr, "momentum"))
    # --- Volatility regime: Bollinger + Keltner + ATR (CORRELATED -> one group) ---
    mid, up, loB, pb, bw = ind.bollinger(closes)
    if _last(pb) is not None:
        pbv = _last(pb)
        stance = "risk" if pbv >= 1.0 else "bull" if pbv >= 0.8 else "bear" if pbv <= 0.2 else "neutral"
        out.append(_ind("Bollinger %b", round(pbv, 2), stance,
                        "%%b %.2f — %s" % (pbv, "at/above upper band" if pbv >= 1 else "upper half" if pbv >= 0.5 else "lower half"), "volatility"))
    kmid, kup, klo = _keltner(closes, bars)
    if kup is not None:
        stance = "risk" if price >= kup else "bull" if price >= kmid else "bear" if price <= klo else "neutral"
        out.append(_ind("Keltner", round(kmid, 2), stance,
                        "Price %s Keltner mid (%.2f)" % ("above" if price >= kmid else "below", kmid), "volatility"))
    atrv = _last(ind.atr(bars))
    if atrv is not None:
        out.append(_ind("ATR %", round(100 * atrv / price, 2), "neutral",
                        "ATR is %.1f%% of price (position/stop sizing)" % (100 * atrv / price), "volatility"))
    # --- Breakout: Donchian ---
    dhi, dlo, dc = _donchian(bars, m["don"])
    if dhi is not None:
        stance = "bull" if dc >= dhi else "bear" if dc <= dlo else "neutral"
        out.append(_ind("Donchian %d" % m["don"], round(dhi, 2), stance,
                        "Close %s" % ("broke %d-bar high" % m["don"] if dc >= dhi else
                                      "broke %d-bar low" % m["don"] if dc <= dlo else "inside the channel"), "breakout"))
    # --- Volume: OBV slope + relative volume (+ VWAP for intraday) ---
    obv = ind.obv(bars)
    if len([x for x in obv if x is not None]) > 20:
        slv = ind.slope_pct([x for x in obv if x is not None], 20)
        if slv is not None:
            out.append(_ind("OBV slope", round(slv, 1), "bull" if slv > 3 else "bear" if slv < -3 else "neutral",
                            "OBV %s" % ("rising (accumulation)" if slv > 3 else "falling (distribution)" if slv < -3 else "flat"), "volume"))
    rv = _rel_volume(bars)
    if rv is not None:
        out.append(_ind("Relative volume", rv, "bull" if rv >= 1.3 else "neutral" if rv >= 0.7 else "bear",
                        "%.1fx the 20-bar average volume" % rv, "volume"))
    if style == "intraday":
        vw = _vwap(bars)
        if vw is not None:
            out.append(_ind("VWAP", vw, "bull" if price >= vw else "bear",
                            "Price %s VWAP (%.2f)" % ("above" if price >= vw else "below", vw), "volume"))
    sr_lv = ind.support_resistance(bars, price)
    return {"price": price, "indicators": out, "support": sr_lv.get("support"),
            "resistance": sr_lv.get("resistance"), "atr": atrv, "rsi": rsi,
            "ema_slow": esv, "ema_slow_period": m["ema_slow"]}


# Factor weights (sum of trend+momentum+breakout+volume+regime). Volatility is a
# risk/context factor, not a directional vote, so it is excluded from the score.
_W = {"trend": 2.0, "momentum": 1.5, "breakout": 1.5, "volume": 1.0, "regime": 1.0}


def _factor(group, items):
    votes = [i for i in items if i["group"] == group]
    bull = sum(1 for i in votes if i["stance"] == "bull")
    bear = sum(1 for i in votes if i["stance"] == "bear")
    if not votes or bull == bear:
        return "neutral", 0.0, votes
    stance = "bull" if bull > bear else "bear"
    # one net vote per FACTOR (correlated indicators inside a group never stack)
    return stance, (1.0 if stance == "bull" else -1.0), votes


def analyse(style, bars, regime_hz, optimize_rec, data_status="AVAILABLE_VALIDATED", interval_ok=True):
    m = STYLE_META[style]
    base = {"style": style, "label": STYLE_LABEL[style], "methodology_version": METHODOLOGY_VERSION,
            "interval": m["interval"]}
    if not interval_ok:
        return dict(base, recommendation="INSUFFICIENT EVIDENCE", evidence_strength="INSUFFICIENT",
                    reason="No reliable %s data for this stock — intraday candles unavailable from the free feed." % m["interval"],
                    factors=[], indicators=[], conflicts=[])
    if not bars or len(bars) < m["min_bars"] or data_status not in ("AVAILABLE_VALIDATED",):
        return dict(base, recommendation="INSUFFICIENT EVIDENCE", evidence_strength="INSUFFICIENT",
                    reason="Not enough validated %s history (need %d bars)." % (m["interval"], m["min_bars"]),
                    factors=[], indicators=[], conflicts=[])

    r = readings(style, bars)
    items = r["indicators"]
    price = r["price"]

    factors = []
    score = 0.0
    for g in ("trend", "momentum", "breakout", "volume"):
        st, v, votes = _factor(g, items)
        score += v * _W[g]
        factors.append({"factor": g, "stance": st, "detail":
                        ", ".join("%s %s" % (i["name"], i["stance"]) for i in votes) or "no reading"})
    # market regime factor (from the reused regime engine)
    reg_trend = (regime_hz or {}).get("trend")
    reg_vote = 1.0 if reg_trend == "BULLISH" else -1.0 if reg_trend == "BEARISH" else 0.0
    score += reg_vote * _W["regime"]
    factors.append({"factor": "regime", "stance": "bull" if reg_vote > 0 else "bear" if reg_vote < 0 else "neutral",
                    "detail": "Stock regime %s" % (reg_trend or "n/a")})

    supporting = [i for i in items if i["stance"] in ("bull",)]
    contradicting = [i for i in items if i["stance"] in ("bear",)]
    risks = [i for i in items if i["stance"] == "risk"]
    overbought = any(i["stance"] == "risk" and i["name"] in ("RSI", "Stoch RSI", "Bollinger %b") for i in items)

    # historical reliability from the existing Phase-3 walk-forward (reused, not recomputed)
    opt_status = (optimize_rec or {}).get("optimization_status")
    wf = (optimize_rec or {}).get("walk_forward") or {}
    rel = wf.get("reliability") or {}
    reliable = opt_status == "COMPLETED" and (wf.get("metrics") or {}).get("profit_factor", 0) and \
        (rel.get("positive_fold_frac", 0) or 0) >= 0.5

    trend_f = next(f for f in factors if f["factor"] == "trend")
    mom_f = next(f for f in factors if f["factor"] == "momentum")
    brk_f = next(f for f in factors if f["factor"] == "breakout")
    vol_f = next(f for f in factors if f["factor"] == "volume")
    bull_factors = sum(1 for f in factors if f["stance"] == "bull")
    bear_factors = sum(1 for f in factors if f["stance"] == "bear")

    # ----- recommendation gate (defined & conservative) -----
    rec, why = "WAIT", "Mixed signals — no clear multi-indicator edge right now."
    if reg_trend == "BEARISH" and trend_f["stance"] == "bear":
        rec, why = "SELL", "Downtrend confirmed by trend indicators and a bearish regime — exit/avoid longs (not a short)."
    elif trend_f["stance"] == "bear" and mom_f["stance"] == "bear":
        rec, why = "SELL", "Trend and momentum both bearish."
    elif trend_f["stance"] == "bull":
        strong = (mom_f["stance"] == "bull" and brk_f["stance"] == "bull" and vol_f["stance"] == "bull"
                  and reg_trend != "BEARISH" and not overbought and reliable and score >= 5.0)
        if strong:
            rec, why = "STRONG BUY", "Trend, momentum, a fresh breakout and volume all agree, not overbought, with a historically reliable configuration."
        elif mom_f["stance"] == "bull" and (brk_f["stance"] == "bull" or vol_f["stance"] == "bull") and not overbought and reg_trend != "BEARISH":
            rec, why = "BUY", "Trend and momentum are bullish with breakout/volume support and no overbought extreme."
        elif overbought:
            rec, why = "HOLD", "Uptrend intact but momentum is overbought — no fresh low-risk entry."
        else:
            rec, why = "HOLD", "Uptrend intact but momentum/breakout/volume don't yet confirm a fresh entry."
    elif trend_f["stance"] == "neutral" and mom_f["stance"] == "bull":
        rec, why = "WAIT", "Momentum is turning up but the trend isn't established — wait for confirmation."

    # evidence strength — agreement + reliability + regime + data; conflicts lower it
    level = 1
    if bull_factors >= 3 or bear_factors >= 3:
        level += 1
    if reliable:
        level += 1
    if contradicting and supporting and min(len(contradicting), len(supporting)) / max(len(contradicting), len(supporting)) >= 0.5:
        level -= 1
    if overbought:
        level -= 1
    level = max(1, min(3, level))
    strength = {3: "HIGH", 2: "MODERATE", 1: "LOW"}[level]
    if rec == "INSUFFICIENT EVIDENCE":
        strength = "INSUFFICIENT"

    # entry / stop / invalidation (only where computable)
    levels = {}
    if rec in ("STRONG BUY", "BUY") and r["atr"]:
        stop = round(price - m["atr_k"] * r["atr"], 2)
        levels = {"entry_ref": round(price, 2), "stop": stop,
                  "risk_pct": round(100 * (price - stop) / price, 2),
                  "invalidation": "Close below EMA%d (~%.2f)%s" % (
                      r["ema_slow_period"], r["ema_slow"] or 0,
                      " or below support ~%.2f" % r["support"] if r["support"] else "")}
    elif rec == "SELL" and r.get("resistance"):
        levels = {"invalidation": "A close back above resistance ~%.2f would negate the exit view." % r["resistance"]}

    conflicts = []
    if trend_f["stance"] == "bull" and overbought:
        conflicts.append("Trend is up but momentum is overbought — higher pullback risk.")
    if trend_f["stance"] == "bull" and vol_f["stance"] == "bear":
        conflicts.append("Price trend is up but volume isn't confirming.")
    if brk_f["stance"] == "bull" and not reliable:
        conflicts.append("Breakout present but this stock has no historically reliable configuration — treat with caution.")

    return dict(base, recommendation=rec, evidence_strength=strength, reason=why,
                net_score=round(score, 2), bull_factors=bull_factors, bear_factors=bear_factors,
                factors=factors,
                indicators=items,
                supporting=[{"name": i["name"], "value": i["value"], "interpretation": i["interpretation"]} for i in supporting],
                contradicting=[{"name": i["name"], "value": i["value"], "interpretation": i["interpretation"]} for i in contradicting],
                risks=[{"name": i["name"], "value": i["value"], "interpretation": i["interpretation"]} for i in risks],
                conflicts=conflicts,
                reliability={"source": "Phase-3 walk-forward (reused)", "status": opt_status,
                             "best_config": (optimize_rec or {}).get("best_config_overall"),
                             "oos_trades": (wf.get("metrics") or {}).get("trades"),
                             "win_rate": (wf.get("metrics") or {}).get("win_rate"),
                             "profit_factor": (wf.get("metrics") or {}).get("profit_factor"),
                             "expectancy_pct": (wf.get("metrics") or {}).get("expectancy_pct"),
                             "max_drawdown_pct": (wf.get("metrics") or {}).get("max_drawdown_pct"),
                             "positive_fold_frac": rel.get("positive_fold_frac"), "reliable": bool(reliable)},
                levels=levels,
                price=round(price, 2))


def summarise(records):
    by_style = {s: {} for s in STYLES}
    for r in records.values():
        for s in STYLES:
            lab = (r["styles"].get(s) or {}).get("recommendation", "INSUFFICIENT EVIDENCE")
            by_style[s][lab] = by_style[s].get(lab, 0) + 1
    return {"instruments": len(records), "recommendation_counts": by_style}


def best_opportunities(records, style, limit=8):
    """Top STRONG BUY/BUY for a style, ranked by rec then evidence then score."""
    rank_rec = {"STRONG BUY": 0, "BUY": 1}
    rank_ev = {"HIGH": 0, "MODERATE": 1, "LOW": 2}
    picks = []
    for sym, r in records.items():
        s = r["styles"].get(style) or {}
        if s.get("recommendation") in rank_rec:
            picks.append((rank_rec[s["recommendation"]], rank_ev.get(s.get("evidence_strength"), 3),
                          -(s.get("net_score") or 0), sym, r, s))
    picks.sort()
    return [{"symbol": sym, "name": r.get("name"), **{k: s.get(k) for k in
             ("recommendation", "evidence_strength", "reason", "price", "net_score")},
             "top_support": [i["name"] for i in (s.get("supporting") or [])[:4]],
             "top_conflict": [i["name"] for i in (s.get("contradicting") or [])[:2]]}
            for _, _, _, sym, r, s in picks[:limit]]
