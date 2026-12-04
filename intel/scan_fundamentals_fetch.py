"""Option A · Layer 1 batch — collect SUPPLEMENTARY fundamentals for the whole
201-stock universe from Yahoo quoteSummary, with full provenance.

Resumable, cached, rate-limited, and it keeps a failure log. It writes ONE file,
data/fundamentals_fetch.json (so it never trips the per-stock file-count
guardrail), plus a small resume-state file. It touches nothing else: not
fundamentals.json, not quality.py, not the engine, thresholds or weights.

Run from the repo root:
    python -m intel.scan_fundamentals_fetch              # resume (skip fresh/ok)
    python -m intel.scan_fundamentals_fetch --fresh      # refetch everything
    python -m intel.scan_fundamentals_fetch --limit 20   # first N (testing)
    python -m intel.scan_fundamentals_fetch --stale-days 3

Caching: a stock whose last successful fetch is younger than --stale-days is kept
as-is and not re-downloaded (brief: "avoid repeatedly downloading unchanged
information"). A not_found symbol is remembered and not retried within the run.
"""
import os
import sys
import time
import datetime as _dt

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from intel.fundamentals_fetch import (YahooFundamentals, PROVIDER, RELIABILITY,  # noqa: E402
                                      PROVIDER_NOTE, CAVEATS)
from intel.fundamentals_fetch import _now_iso  # noqa: E402
from intel.scan_universe import _load_universe  # noqa: E402
from intel.store import JsonFileStore  # noqa: E402

DELAY = 0.6        # polite spacing between stocks (rate-limit aware)
RETRIES = 3        # for TRANSIENT feed errors only (never for not_found)
BACKOFF = 1.7
STALE_DAYS = 7     # a successful record younger than this is reused, not refetched

LIMITATIONS = [
    "SUPPLEMENTARY tier only: Yahoo quoteSummary is delayed, a third-party "
    "aggregate, not reconciled to official filings and not licensed for "
    "redistribution. Never presented as a verified figure.",
    "Coverage is partial: some PSU / newly-listed / renamed tickers return no "
    "data (e.g. a renamed symbol 404s). Those are logged as failures, never faked.",
    "Growth fields are trailing ~1-year YoY, not 3-year CAGR; they do not feed "
    "the CAGR gates.",
    "Promoter holding & pledge and bank asset-quality (GNPA/NNPA/NIM) are NOT "
    "here — Layer 2 (official exchange filings) covers those.",
]


def _age_days(iso):
    try:
        d = _dt.datetime.fromisoformat(iso.replace("Z", "+00:00"))
        return (_dt.datetime.now(_dt.timezone.utc) - d).total_seconds() / 86400.0
    except Exception:  # noqa: BLE001
        return None


def _fetch_with_retries(src, sym):
    last = None
    for attempt in range(RETRIES):
        r = src.fetch(sym)
        if r.get("ok"):
            return r
        last = r
        if (r.get("error") or {}).get("code") == "not_found":
            return r  # permanent — do not retry
        time.sleep(DELAY * (BACKOFF ** attempt))
    return last


def _compact(r):
    """Store a compact per-stock record (drop the bulky provider note/caveats —
    those live once at the top level)."""
    base = {"ok": r.get("ok"), "retrieved_at": r.get("retrieved_at"),
            "source_url": r.get("source_url"), "period": r.get("period"),
            "metrics_present": r.get("metrics_present", 0),
            "reliability": RELIABILITY}
    if r.get("ok"):
        base["metrics"] = r.get("metrics", {})
    else:
        base["error"] = r.get("error")
    return base


def main():
    args = sys.argv[1:]
    fresh = "--fresh" in args
    limit = stale_days = None
    if "--limit" in args:
        try:
            limit = int(args[args.index("--limit") + 1])
        except Exception:  # noqa: BLE001
            pass
    if "--stale-days" in args:
        try:
            stale_days = int(args[args.index("--stale-days") + 1])
        except Exception:  # noqa: BLE001
            pass
    stale_days = STALE_DAYS if stale_days is None else stale_days

    universe = _load_universe()
    if limit:
        universe = universe[:limit]
    store = JsonFileStore()

    prev = (None if fresh else store.get_fundamentals_fetch()) or {}
    prev_stocks = prev.get("stocks") or {}
    state = (None if fresh else store.get_fundamentals_fetch_state()) or {
        "done": [], "started_at": _now_iso()}
    done = set(state.get("done", []))

    src = YahooFundamentals()
    stocks = dict(prev_stocks)   # start from cache; overwrite as we go
    skipped = fetched_ok = failed = 0
    run_started = _now_iso()

    print("Layer 1 supplementary fetch: %d stocks%s ..." % (len(universe), " [resume]" if done else ""))
    for i, (sym, name) in enumerate(universe, 1):
        cached = prev_stocks.get(sym)
        if (not fresh and cached and cached.get("ok")
                and (_age_days(cached.get("retrieved_at")) or 1e9) < stale_days):
            skipped += 1
            stocks[sym] = cached
            done.add(sym)
            continue
        try:
            r = _fetch_with_retries(src, sym)
        except Exception as e:  # noqa: BLE001 — one stock never stops the run
            r = {"ok": False, "retrieved_at": _now_iso(), "metrics_present": 0,
                 "error": {"code": "scan_exception", "message": str(e)[:160]}}
        rec = _compact(r)
        rec["name"] = name
        stocks[sym] = rec
        done.add(sym)
        if rec["ok"]:
            fetched_ok += 1
        else:
            failed += 1
        # Persist progress each step so a crash resumes cleanly.
        store.put_fundamentals_fetch_state({"done": sorted(done),
                                            "started_at": state.get("started_at"),
                                            "updated_at": _now_iso()})
        if i % 10 == 0 or not rec["ok"]:
            print("  [%d/%d] %-14s %s%s" % (i, len(universe), sym,
                  ("ok %d metrics" % rec["metrics_present"]) if rec["ok"] else "FAIL",
                  "" if rec["ok"] else " (%s)" % (rec.get("error") or {}).get("code")))
        time.sleep(DELAY)

    # ---- summary over the FULL universe (never extrapolated) ----
    metric_fill = {}
    with_any = not_found = feed_fail = 0
    failures = []
    for sym, name in _load_universe():
        rec = stocks.get(sym)
        if not rec:
            continue
        if rec.get("ok"):
            if rec.get("metrics_present"):
                with_any += 1
            for k in (rec.get("metrics") or {}):
                metric_fill[k] = metric_fill.get(k, 0) + 1
        else:
            code = (rec.get("error") or {}).get("code")
            if code == "not_found":
                not_found += 1
            else:
                feed_fail += 1
            failures.append({"symbol": sym, "name": rec.get("name") or name,
                             "error": rec.get("error")})

    out = {
        "generated_at": _now_iso(), "layer": "A1-supplementary",
        "provider": PROVIDER, "reliability": RELIABILITY, "provider_note": PROVIDER_NOTE,
        "caveats": CAVEATS, "limitations": LIMITATIONS,
        "universe_size": len(_load_universe()),
        "counts": {"fetched_ok": sum(1 for r in stocks.values() if r.get("ok")),
                   "with_any_metric": with_any,
                   "failed": sum(1 for r in stocks.values() if not r.get("ok")),
                   "not_found": not_found, "feed_failures": feed_fail,
                   "skipped_fresh_cache": skipped},
        "metric_fill": dict(sorted(metric_fill.items(), key=lambda kv: -kv[1])),
        "failures": failures,
        "stocks": stocks,
    }
    store.put_fundamentals_fetch(out)
    store.append_run({"run": "fundamentals_fetch", "run_started": run_started,
                      "finished_at": _now_iso(), "fetched_ok": fetched_ok,
                      "failed": failed, "skipped": skipped,
                      "universe_size": len(_load_universe()), "storage": store.usage()})
    print("\nDone. ok=%d  with_metrics=%d  failed=%d (not_found=%d, feed=%d)  skipped_fresh=%d"
          % (out["counts"]["fetched_ok"], with_any, out["counts"]["failed"],
             not_found, feed_fail, skipped))
    print("storage:", store.usage())


if __name__ == "__main__":
    main()
