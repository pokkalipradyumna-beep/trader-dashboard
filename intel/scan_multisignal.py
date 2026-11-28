"""Multi-indicator batch for the 201-stock universe, three styles each.

Reuses: YahooSource (prices), regime.json (stock regime), optimize.json (Phase-3
walk-forward reliability). Fetches daily 2y once per stock (serves swing AND
positional) and intraday 15m best-effort (intraday style). Writes
data/multisignal.json. Fault-tolerant and non-destructive: one failed stock is
kept as INSUFFICIENT EVIDENCE, and a run that produces nothing leaves the prior
file in place. No existing engine, strategy, recommendation or history is touched.

Run from the repo root:
    python -m intel.scan_multisignal [--limit N] [--no-intraday]
"""
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from intel import multisignal as ms  # noqa: E402
from intel.datasource import YahooSource, _now_iso  # noqa: E402
from intel.scan_universe import _load_universe  # noqa: E402
from intel.store import JsonFileStore  # noqa: E402

DELAY = 0.5
HZ_FOR = {"intraday": "short_term", "swing": "short_term", "positional": "swing"}


def _status(res):
    if not res or not res.get("ok"):
        return None, (res or {}).get("error", {}).get("code")
    return res.get("bars") or [], None


def main():
    args = sys.argv[1:]
    limit = int(args[args.index("--limit") + 1]) if "--limit" in args else None
    do_intraday = "--no-intraday" not in args
    source = YahooSource()
    store = JsonFileStore()
    regime = (store.get_regime() or {}).get("stocks", {})
    optimize = (store.get_optimize() or {}).get("stocks", {})
    universe = _load_universe()
    if limit:
        universe = universe[:limit]
    now = _now_iso()

    records, failed, intraday_ok_n = {}, 0, 0
    for i, (sym, name) in enumerate(universe, 1):
        reg = regime.get(sym) or {}
        hz = reg.get("horizons") or {}
        opt = optimize.get(sym)
        styles = {}
        try:
            daily_res = source.get_history(sym, "1d", "2y")
            time.sleep(DELAY)
            daily, derr = _status(daily_res)
            d_status = "AVAILABLE_VALIDATED" if daily and len(daily) >= 120 else "INSUFFICIENT"
            for style in ("swing", "positional"):
                styles[style] = ms.analyse(style, daily, hz.get(HZ_FOR[style]), opt, d_status)
            # intraday (best-effort, correct interval or INSUFFICIENT)
            if do_intraday:
                intr_res = source.get_history(sym, "15m", "5d")
                time.sleep(DELAY)
                intr, ierr = _status(intr_res)
                ok = bool(intr and len(intr) >= ms.STYLE_META["intraday"]["min_bars"])
                styles["intraday"] = ms.analyse("intraday", intr if ok else None, hz.get("short_term"),
                                                opt, "AVAILABLE_VALIDATED" if ok else "INSUFFICIENT",
                                                interval_ok=ok)
                if ok:
                    intraday_ok_n += 1
            else:
                styles["intraday"] = ms.analyse("intraday", None, hz.get("short_term"), opt,
                                                "INSUFFICIENT", interval_ok=False)
        except Exception as e:  # noqa: BLE001 — one stock never stops the run
            failed += 1
            for style in ms.STYLES:
                styles.setdefault(style, {"style": style, "label": ms.STYLE_LABEL[style],
                                          "recommendation": "INSUFFICIENT EVIDENCE",
                                          "evidence_strength": "INSUFFICIENT",
                                          "reason": "Scan error: %s" % str(e)[:120], "indicators": [], "factors": []})
        records[sym] = {"symbol": sym, "name": name, "generated_at": now, "styles": styles}
        sw = styles["swing"]
        print("  [%d/%d] %-16s swing=%s/%s pos=%s intr=%s" % (
            i, len(universe), sym, sw.get("recommendation"), sw.get("evidence_strength"),
            styles["positional"].get("recommendation"), styles["intraday"].get("recommendation")))

    if not records and store.get_multisignal():
        print("No records this run; keeping previous multisignal.json.")
        return
    summary = ms.summarise(records)
    out = {"generated_at": now, "methodology_version": ms.METHODOLOGY_VERSION,
           "universe_size": len(universe), "fetch_failures": failed,
           "intraday_available": intraday_ok_n,
           "summary": summary,
           "opportunities": {s: ms.best_opportunities(records, s) for s in ms.STYLES},
           "limitations": [
               "Independent of the TIS recommendation, weekly 9/21/50 strategy, predictive outlook and commodities engine.",
               "Intraday uses 15-minute candles where the free feed provides them; otherwise INSUFFICIENT EVIDENCE (never faked from daily).",
               "Historical reliability is reused from the Phase-3 walk-forward (per-stock config leaderboard), not re-optimised here.",
               "Correlated band indicators (Bollinger/Keltner/ATR) are collapsed into one volatility factor so agreement never triple-counts.",
               "Yahoo delayed prices, not independently verified. No probability or guaranteed return.",
           ],
           "stocks": records}
    store.put_multisignal(out)
    print("\nDone. stocks=%d failed=%d intraday_ok=%d" % (len(records), failed, intraday_ok_n))
    for s in ms.STYLES:
        print("  %s:" % s, summary["recommendation_counts"][s])


if __name__ == "__main__":
    main()
