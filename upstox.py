#!/usr/bin/env python3
"""INVESTOR - Investor Intelligence System: Upstox API V3 integration (Phase 1).

Standard library only. SERVER-SIDE ONLY.

Reads the access token from the environment variable UPSTOX_ANALYTICS_TOKEN and
NEVER returns it, logs it, puts it in a URL, or exposes it to the browser. All
endpoints here are the official Upstox API **V3** (JSON / REST) - no deprecated
V2, and no WebSocket in this phase (a live tick stream needs a persistent worker,
which has no free home in this serverless architecture; see the project notes).

What Phase 1 covers (REST, verifiable in a 60s serverless call):
  * Auth check (Bearer token)                 -> every call
  * Instrument-key mapping                     -> instrument master (NSE.json.gz)
  * Market Quotes V3 (LTP + full quote)        -> /v3/market-quote/ltp, /quotes
  * Historical Candle V3 (daily/weekly/...)    -> /v3/historical-candle/...
  * Intraday Candle V3 (1-min, today)          -> /v3/historical-candle/intraday/...
  * Exchange-timestamp handling (IST)          -> parsed to tz-aware IST
  * Safe error handling (no credential leak)   -> error envelope -> masked dict

Official references (fetched 2026-11-30):
  https://upstox.com/developer/api-documentation/v3/get-historical-candle-data
  https://upstox.com/developer/api-documentation/v3/get-intra-day-candle-data
  https://upstox.com/developer/api-documentation/ltp-v3
  https://upstox.com/developer/api-documentation/get-full-market-quote-v3
  https://upstox.com/developer/api-documentation/instruments
"""
import datetime as _dt
import gzip
import json
import os
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
API = "https://api.upstox.com"
INSTRUMENTS_NSE = "https://assets.upstox.com/market-quote/instruments/exchange/NSE.json.gz"
TOKEN_ENV = "UPSTOX_ANALYTICS_TOKEN"
UA = "INVESTOR-IIS/1.0 (+market-data)"
IST = _dt.timezone(_dt.timedelta(hours=5, minutes=30))

# TLS context mirrors engine.py (relaxed strict-X509 for host compatibility).
_SSL_CTX = ssl.create_default_context()
try:
    _SSL_CTX.verify_flags &= ~ssl.VERIFY_X509_STRICT
except AttributeError:  # older Pythons
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
_HOLIDAYS_FILE = os.path.join(HERE, "data", "nse_holidays.json")

# The five Phase-1 test instruments. Keys are resolved from the live instrument
# master (authoritative). These fallbacks are used ONLY if the master download
# fails, and are reported as "fallback" so an unverified key is never silently
# trusted. RELIANCE's key is verified against the Upstox docs sample record.
_FALLBACK_KEYS = {
    "RELIANCE": "NSE_EQ|INE002A01018",   # verified (Upstox docs sample)
    "ICICIBANK": "NSE_EQ|INE090A01021",  # unverified fallback
    "HDFCBANK": "NSE_EQ|INE040A01034",   # unverified fallback
    "SBIN": "NSE_EQ|INE062A01020",       # unverified fallback
    "NIFTY 50": "NSE_INDEX|Nifty 50",    # unverified fallback
}
TEST_SYMBOLS = ["RELIANCE", "ICICIBANK", "HDFCBANK", "SBIN", "NIFTY 50"]


class UpstoxError(Exception):
    """Carries a safe, credential-free error payload."""
    def __init__(self, code, message, http=None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.http = http

    def as_dict(self):
        return {"code": self.code, "message": self.message, "http": self.http}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _now_ist():
    return _dt.datetime.now(IST).replace(microsecond=0)


def _iso(dtobj):
    return dtobj.isoformat() if dtobj else None


def token_present():
    return bool(os.environ.get(TOKEN_ENV, "").strip())


def _token():
    t = os.environ.get(TOKEN_ENV, "").strip()
    if not t:
        raise UpstoxError("no_token",
                          "UPSTOX_ANALYTICS_TOKEN is not set in the server environment.",
                          http=None)
    return t


def _scrub(text):
    """Defensive: never let the token appear in an error string, even if some
    future code path were to include it. The token is never placed in a URL."""
    tok = os.environ.get(TOKEN_ENV, "").strip()
    s = str(text)
    if tok and tok in s:
        s = s.replace(tok, "***REDACTED***")
    return s[:300]


def _request(path, params=None, timeout=25):
    """GET an Upstox V3 JSON endpoint. Returns parsed `data`. Raises UpstoxError
    with a masked, credential-free payload on any failure."""
    url = API + path
    if params:
        url += "?" + urllib.parse.urlencode(params, safe="|,: ")
    req = urllib.request.Request(url, headers={
        "Authorization": "Bearer " + _token(),
        "Accept": "application/json",
        "User-Agent": UA,
    })
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=_SSL_CTX) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise _from_http(e)
    except urllib.error.URLError as e:
        raise UpstoxError("network", "Could not reach Upstox: " + _scrub(e.reason))
    except Exception as e:  # noqa: BLE001 - TLS/parse/other
        raise UpstoxError("feed_down", _scrub(e))
    if isinstance(body, dict) and body.get("status") == "error":
        raise _from_envelope(body, http=200)
    return (body or {}).get("data", body)


def _from_http(e):
    http = e.code
    try:
        raw = e.read().decode("utf-8", "replace")
    except Exception:  # noqa: BLE001
        raw = ""
    try:
        payload = json.loads(raw)
    except Exception:  # noqa: BLE001
        payload = None
    if isinstance(payload, dict) and payload.get("errors"):
        return _from_envelope(payload, http=http)
    if http == 401:
        return UpstoxError("unauthorized",
                           "Upstox rejected the token (401). The token is missing, wrong, or expired.", http=401)
    if http == 429:
        return UpstoxError("rate_limited", "Upstox rate limit hit (429).", http=429)
    # Surface a scrubbed snippet of the raw body so a non-envelope error (e.g. a
    # gateway/geo block, or an entitlement message) can be diagnosed. The token is
    # never in the response body; _scrub is a belt-and-suspenders guard.
    snippet = _scrub(raw).strip().replace("\n", " ")[:180]
    msg = ("Upstox returned HTTP %d." % http) + (" Body: " + snippet if snippet else " (empty body)")
    return UpstoxError("http_%d" % http, msg, http=http)


def _from_envelope(body, http=None):
    errs = body.get("errors") or []
    first = errs[0] if errs else {}
    code = first.get("error_code") or "error"
    msg = _scrub(first.get("message") or "Upstox error")
    return UpstoxError(code, msg, http=http)


def _parse_ts(s):
    """Parse an Upstox timestamp (ISO-8601 with +05:30, or ms epoch) to a
    tz-aware IST datetime. Returns None on failure (never raises)."""
    if s is None:
        return None
    try:
        if isinstance(s, (int, float)) or (isinstance(s, str) and s.isdigit()):
            ms = int(s)
            return _dt.datetime.fromtimestamp(ms / 1000.0, IST)
        d = _dt.datetime.fromisoformat(str(s))
        if d.tzinfo is None:
            d = d.replace(tzinfo=IST)
        return d.astimezone(IST)
    except Exception:  # noqa: BLE001
        return None


# ---------------------------------------------------------------------------
# Instrument master -> instrument-key mapping
# ---------------------------------------------------------------------------
_INSTR_CACHE = {"ts": 0.0, "eq": {}, "index": {}, "source": None}
_INSTR_TTL = 6 * 3600  # refreshed ~6 AM daily upstream; 6h local cache is safe


def _load_instruments(force=False):
    """Download + parse the NSE instrument master into symbol->key maps.
    Returns (eq_map, index_map). Raises UpstoxError on download/parse failure."""
    now = time.time()
    if not force and _INSTR_CACHE["ts"] and (now - _INSTR_CACHE["ts"]) < _INSTR_TTL:
        return _INSTR_CACHE["eq"], _INSTR_CACHE["index"]
    req = urllib.request.Request(INSTRUMENTS_NSE, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=30, context=_SSL_CTX) as resp:
            raw = resp.read()
        rows = json.loads(gzip.decompress(raw).decode("utf-8"))
    except Exception as e:  # noqa: BLE001
        raise UpstoxError("instruments_unavailable",
                          "Could not load the Upstox instrument master: " + _scrub(e))
    eq, idx = {}, {}
    for r in rows:
        try:
            seg = r.get("segment")
            key = r.get("instrument_key")
            tsym = (r.get("trading_symbol") or "").strip()
            name = (r.get("name") or "").strip()
            if not key:
                continue
            if seg == "NSE_EQ" and r.get("instrument_type") == "EQ" and tsym:
                eq[tsym.upper()] = key
            elif seg == "NSE_INDEX":
                if tsym:
                    idx[tsym.upper()] = key
                if name:
                    idx[name.upper()] = key
        except Exception:  # noqa: BLE001 - skip any malformed row
            continue
    _INSTR_CACHE.update(ts=now, eq=eq, index=idx, source=INSTRUMENTS_NSE)
    return eq, idx


def resolve_key(symbol):
    """Map a plain symbol to an Upstox instrument_key. Accepts 'RELIANCE',
    'RELIANCE.NS', 'NIFTY 50', 'NIFTY50'. Returns (key, source) where source is
    'master', 'fallback', or None if unresolved."""
    s = (symbol or "").strip().upper().replace(".NS", "").replace(".BO", "")
    try:
        eq, idx = _load_instruments()
    except UpstoxError:
        eq, idx = {}, {}
    if s in eq:
        return eq[s], "master"
    if s in idx:
        return idx[s], "master"
    # Index name variants (NIFTY50 -> NIFTY 50)
    sv = s.replace("NIFTY50", "NIFTY 50")
    if sv in idx:
        return idx[sv], "master"
    if s in _FALLBACK_KEYS:
        return _FALLBACK_KEYS[s], "fallback"
    if sv in _FALLBACK_KEYS:
        return _FALLBACK_KEYS[sv], "fallback"
    return None, None


# ---------------------------------------------------------------------------
# Market Quotes V3
# ---------------------------------------------------------------------------
def ltp(keys):
    """LTP for up to 500 instrument keys. Returns the raw data map keyed by
    '<EXCHANGE>:<SYMBOL>'."""
    if not keys:
        return {}
    return _request("/v3/market-quote/ltp", {"instrument_key": ",".join(keys)}) or {}


def full_quote(keys):
    """Full market quote for up to 500 instrument keys (ohlc, last_price,
    prev_close, timestamp, year high/low, ...). Returns the raw data map."""
    if not keys:
        return {}
    return _request("/v3/market-quote/quotes", {"instrument_key": ",".join(keys)}) or {}


# ---------------------------------------------------------------------------
# Historical / Intraday Candle V3
# ---------------------------------------------------------------------------
_UNIT_INTERVALS = {"minutes": range(1, 301), "hours": range(1, 6),
                   "days": (1,), "weeks": (1,), "months": (1,)}


def _parse_candles(data):
    """Upstox returns data.candles as arrays: [ts, open, high, low, close,
    volume, oi]. Convert to dicts with a parsed IST timestamp. Never invents
    data; a malformed row is skipped."""
    out = []
    for c in (data or {}).get("candles", []) or []:
        try:
            ts = _parse_ts(c[0])
            out.append({"t": _iso(ts), "epoch": int(ts.timestamp()) if ts else None,
                        "open": c[1], "high": c[2], "low": c[3], "close": c[4],
                        "volume": c[5], "oi": c[6] if len(c) > 6 else None})
        except Exception:  # noqa: BLE001
            continue
    # Upstox returns newest-first; normalise to oldest-first for charting.
    out.sort(key=lambda b: b["epoch"] or 0)
    return out


def historical(key, unit, interval, to_date, from_date=None):
    """Historical Candle V3. `to_date`/`from_date` are 'YYYY-MM-DD' (to first).
    Returns a list of candle dicts (oldest first)."""
    ek = urllib.parse.quote(key, safe="")
    path = "/v3/historical-candle/%s/%s/%s/%s" % (ek, unit, interval, to_date)
    if from_date:
        path += "/" + from_date
    return _parse_candles(_request(path))


def intraday(key, unit, interval):
    """Intraday Candle V3 (current trading day). Returns candle dicts."""
    ek = urllib.parse.quote(key, safe="")
    path = "/v3/historical-candle/intraday/%s/%s/%s" % (ek, unit, interval)
    return _parse_candles(_request(path))


# ---------------------------------------------------------------------------
# Market status (IST, NSE equity session)
# ---------------------------------------------------------------------------
def _holidays():
    try:
        with open(_HOLIDAYS_FILE, encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, dict):
            hs = d.get("holidays") or d.get("dates") or []
        else:
            hs = d
        return set(str(x)[:10] for x in hs)
    except Exception:  # noqa: BLE001
        return set()


def market_status(now=None):
    """Best-effort NSE equity session status from the IST clock + holiday list.
    This is a *schedule* check, not proof of a live feed - freshness is judged
    separately from the exchange timestamp on each quote."""
    now = now or _now_ist()
    d = now.date().isoformat()
    is_weekday = now.weekday() < 5
    is_holiday = d in _holidays()
    open_t = now.replace(hour=9, minute=15, second=0, microsecond=0)
    close_t = now.replace(hour=15, minute=30, second=0, microsecond=0)
    is_open = is_weekday and not is_holiday and (open_t <= now <= close_t)
    return {"as_of_ist": _iso(now), "is_open": is_open,
            "weekday": is_weekday, "holiday": is_holiday,
            "session": "09:15-15:30 IST, Mon-Fri (excl. NSE holidays)"}


# ---------------------------------------------------------------------------
# Phase-1 connection test (the /api/upstox/test payload)
# ---------------------------------------------------------------------------
_LAST = {"ts": 0.0, "result": None}
_TEST_TTL = 15  # short cache so the endpoint can't be hammered into Upstox


def connection_test(symbols=None):
    """Run the five-instrument Phase-1 integration test and return a structured,
    credential-free report. Cached for a few seconds against hammering."""
    now = time.time()
    if _LAST["result"] is not None and (now - _LAST["ts"]) < _TEST_TTL:
        out = dict(_LAST["result"])
        out["cached"] = True
        return out
    out = _run_test(symbols or TEST_SYMBOLS)
    _LAST.update(ts=now, result=out)
    return out


def _check(ok, note):
    return {"status": "PASS" if ok else "FAIL", "note": note}


def _run_test(symbols):
    nowist = _now_ist()
    report = {
        "product": "INVESTOR - Investor Intelligence System",
        "phase": "1 - Upstox connection test",
        "provider": "Upstox API V3 (REST)",
        "retrieved_at_ist": _iso(nowist),
        "token_present": token_present(),
        "market_status": market_status(nowist),
        "instrument_source": INSTRUMENTS_NSE,
        "endpoints_used": {
            "ltp": "GET /v3/market-quote/ltp",
            "full_quote": "GET /v3/market-quote/quotes",
            "historical": "GET /v3/historical-candle/{key}/{unit}/{interval}/{to}/{from}",
            "intraday": "GET /v3/historical-candle/intraday/{key}/{unit}/{interval}",
        },
        "instruments": [], "quotes": {}, "historical_daily": {},
        "intraday_1m": {}, "checks": {}, "errors": [],
    }

    if not token_present():
        report["auth"] = {"ok": False,
                          "error": {"code": "no_token",
                                    "message": "UPSTOX_ANALYTICS_TOKEN is not set on the server."}}
        report["checks"] = {
            "authentication": _check(False, "No token in server environment."),
            "live_prices": _check(False, "Skipped - no auth."),
            "timestamps": _check(False, "Skipped - no auth."),
            "historical_candles": _check(False, "Skipped - no auth."),
            "intraday_candles": _check(False, "Skipped - no auth."),
            "instrument_mapping": _check(False, "Skipped - no auth."),
            "error_handling": _check(True, "Fail-closed: no token -> no calls made."),
        }
        return report

    # 1) Instrument-key mapping -------------------------------------------------
    master_ok = True
    try:
        _load_instruments()
    except UpstoxError as e:
        master_ok = False
        report["errors"].append({"stage": "instruments", **e.as_dict()})
    keys, key_by_sym = [], {}
    all_master = True
    for sym in symbols:
        k, src = resolve_key(sym)
        if k:
            keys.append(k)
            key_by_sym[sym] = k
            if src != "master":
                all_master = False
        else:
            all_master = False
        report["instruments"].append({"symbol": sym, "instrument_key": k,
                                       "source": src, "mapped": bool(k)})
    mapped_n = sum(1 for i in report["instruments"] if i["mapped"])

    # 2) Auth + live prices (LTP + full quote) ---------------------------------
    auth_ok, ltp_map, fq_map = False, {}, {}
    try:
        ltp_map = ltp(keys)
        auth_ok = True
    except UpstoxError as e:
        report["errors"].append({"stage": "ltp", **e.as_dict()})
        report["auth"] = {"ok": False, "error": e.as_dict()}
    if auth_ok:
        try:
            fq_map = full_quote(keys)
        except UpstoxError as e:
            report["errors"].append({"stage": "full_quote", **e.as_dict()})
        report["auth"] = {"ok": True, "error": None,
                          "note": "Token accepted by Upstox V3."}

    # Index response maps by '<EXCHANGE>:<TRADING_SYMBOL>'. Match a quote back to
    # our instrument_key by its 'instrument_token' field (authoritative).
    def _find_quote(src_map, key):
        for v in src_map.values():
            if isinstance(v, dict) and v.get("instrument_token") == key:
                return v
        return None

    prices_ok, ts_ok = False, False
    for sym in symbols:
        key = key_by_sym.get(sym)
        if not key:
            continue
        q = _find_quote(ltp_map, key) or {}
        fq = _find_quote(fq_map, key) or {}
        last = q.get("last_price")
        if last is None:
            last = fq.get("last_price")
        prev = q.get("cp")
        if prev is None:
            prev = fq.get("prev_close_price")
        exch_ts = _parse_ts(fq.get("timestamp")) or _parse_ts(fq.get("last_trade_time"))
        age = None
        if exch_ts:
            age = round((_now_ist() - exch_ts).total_seconds(), 1)
            ts_ok = True
        if last is not None:
            prices_ok = True
        chg = None
        if last is not None and prev:
            try:
                chg = round((last - prev) / prev * 100, 2)
            except Exception:  # noqa: BLE001
                chg = None
        report["quotes"][sym] = {
            "instrument_key": key,
            "last_price": last,
            "prev_close": prev,
            "change_pct": chg,
            "exchange_timestamp_ist": _iso(exch_ts),
            "feed_age_seconds": age,
            "source": "Upstox",
            "as_of_ist": _iso(_now_ist()),
        }

    # 3) Historical (daily, ~5 trading days) -----------------------------------
    hist_ok = False
    today = nowist.date()
    frm = (today - _dt.timedelta(days=12)).isoformat()
    to = today.isoformat()
    for sym in symbols:
        key = key_by_sym.get(sym)
        if not key:
            report["historical_daily"][sym] = {"ok": False, "error": "no_key"}
            continue
        try:
            bars = historical(key, "days", 1, to, frm)
            last = bars[-1] if bars else None
            report["historical_daily"][sym] = {"ok": bool(bars), "bars": len(bars),
                                                "last": last}
            if bars:
                hist_ok = True
        except UpstoxError as e:
            report["historical_daily"][sym] = {"ok": False, "error": e.as_dict()}
            report["errors"].append({"stage": "historical:" + sym, **e.as_dict()})

    # 4) Intraday (1-minute, current session) ----------------------------------
    intraday_ok = False
    for sym in symbols:
        key = key_by_sym.get(sym)
        if not key:
            report["intraday_1m"][sym] = {"ok": False, "error": "no_key"}
            continue
        try:
            bars = intraday(key, "minutes", 1)
            last = bars[-1] if bars else None
            report["intraday_1m"][sym] = {"ok": bool(bars), "bars": len(bars),
                                          "last": last}
            if bars:
                intraday_ok = True
        except UpstoxError as e:
            report["intraday_1m"][sym] = {"ok": False, "error": e.as_dict()}
            report["errors"].append({"stage": "intraday:" + sym, **e.as_dict()})

    # 5) Error handling: a deliberately bad key must fail safely (no crash) -----
    err_handled = False
    bad_detail = None
    try:
        ltp(["NSE_EQ|THIS_IS_NOT_A_REAL_KEY"])
        bad_detail = "Upstox accepted a bad key (unexpected); handled without crash."
        err_handled = True
    except UpstoxError as e:
        err_handled = True
        bad_detail = "Bad key rejected safely: %s (%s)." % (e.code, e.http)

    report["checks"] = {
        "authentication": _check(auth_ok, report.get("auth", {}).get("note")
                                 or "Token rejected." if not auth_ok else "Token accepted."),
        "live_prices": _check(prices_ok, "%d/%d instruments returned a price."
                              % (sum(1 for s in symbols if report["quotes"].get(s, {}).get("last_price") is not None), len(symbols))),
        "timestamps": _check(ts_ok, "Exchange timestamps parsed to IST and aged vs now."),
        "historical_candles": _check(hist_ok, "Daily candles retrieved (V3)."),
        "intraday_candles": _check(intraday_ok, "1-minute candles retrieved (V3)."
                                   if intraday_ok else "No intraday bars (market closed returns empty - not an error)."),
        "instrument_mapping": _check(mapped_n == len(symbols),
                                     "%d/%d mapped (source: %s)."
                                     % (mapped_n, len(symbols),
                                        "master" if all_master else ("master+fallback" if master_ok else "fallback"))),
        "error_handling": _check(err_handled, bad_detail or "Errors surfaced without exposing credentials."),
    }
    report["summary"] = {
        "all_passed": all(c["status"] == "PASS" for c in report["checks"].values()),
        "passed": [k for k, v in report["checks"].items() if v["status"] == "PASS"],
        "failed": [k for k, v in report["checks"].items() if v["status"] == "FAIL"],
    }
    return report


# ---------------------------------------------------------------------------
# Data-source router: Upstox PRIMARY, Yahoo fallback.
# These functions return data in the SAME shape engine/server already use, or
# None on ANY problem (missing token, unmapped symbol, unsupported interval,
# rate limit, network) so the caller silently falls back to Yahoo. They never
# raise — the worst case is exactly today's Yahoo behaviour, so nothing breaks.
# ---------------------------------------------------------------------------
# interval -> (upstox unit, upstox interval, kind). kind "d" = date-string bars
# (daily/weekly/monthly), "i" = epoch-second bars (intraday). Intervals not here
# (5d, 3mo, 90m) return None -> Yahoo.
_IV_MAP = {
    "1d": ("days", 1, "d"), "1wk": ("weeks", 1, "d"), "1mo": ("months", 1, "d"),
    "1m": ("minutes", 1, "i"), "2m": ("minutes", 2, "i"), "3m": ("minutes", 3, "i"),
    "5m": ("minutes", 5, "i"), "15m": ("minutes", 15, "i"), "30m": ("minutes", 30, "i"),
    "60m": ("hours", 1, "i"), "1h": ("hours", 1, "i"),
}
_RNG_DAYS = {"1d": 2, "5d": 7, "1mo": 33, "3mo": 95, "6mo": 190, "1y": 370,
             "2y": 740, "5y": 1835, "10y": 3665, "ytd": 370, "max": 3665}


def _clean_ohlc(b):
    o, h, l, c = b.get("open"), b.get("high"), b.get("low"), b.get("close")
    if None in (o, h, l, c):
        return False
    try:
        return min(o, h, l, c) > 0 and h >= l
    except TypeError:
        return False


def router_candles(symbol, interval, rng):
    """Upstox candles in engine/server bar shape, or None to fall back to Yahoo."""
    if not token_present():
        return None
    m = _IV_MAP.get(interval)
    if not m:
        return None
    unit, upiv, kind = m
    key, _src = resolve_key(symbol)
    if not key:
        return None
    try:
        today = _now_ist().date()
        if kind == "i":
            win = min(_RNG_DAYS.get(rng, 7), 30 if (unit == "minutes" and upiv <= 15) else 90)
            frm = (today - _dt.timedelta(days=win)).isoformat()
            bars = historical(key, unit, upiv, today.isoformat(), frm)
            try:  # append today's in-progress session for a live-feeling chart
                intr = intraday(key, unit, upiv)
                seen = set(b["epoch"] for b in bars)
                bars = bars + [b for b in intr if b["epoch"] not in seen]
                bars.sort(key=lambda b: b["epoch"] or 0)
            except UpstoxError:
                pass
        else:
            win = _RNG_DAYS.get(rng, 740)
            frm = (today - _dt.timedelta(days=win)).isoformat()
            bars = historical(key, unit, upiv, today.isoformat(), frm)
        if not bars:
            return None
        out = []
        for b in bars:
            if not _clean_ohlc(b):
                continue
            t = b["epoch"] if kind == "i" else (b["t"] or "")[:10]
            if not t:
                continue
            out.append({"time": t, "open": b["open"], "high": b["high"],
                        "low": b["low"], "close": b["close"], "volume": b["volume"] or 0})
        if not out:
            return None
        last = bars[-1]
        as_of = last["epoch"] if (last and last.get("epoch")) else int(time.time())
        return {"currency": "INR", "price": out[-1]["close"], "as_of": as_of,
                "bars": out, "interval": interval, "intraday": kind == "i", "source": "upstox"}
    except UpstoxError:
        return None
    except Exception:  # noqa: BLE001 — never break the caller; fall back to Yahoo
        return None


def router_quote(symbol):
    """Upstox latest quote (LTP + prev close + exchange time), or None -> Yahoo."""
    if not token_present():
        return None
    key, _src = resolve_key(symbol)
    if not key:
        return None
    try:
        fq = full_quote([key])
        q = None
        for v in fq.values():
            if isinstance(v, dict) and v.get("instrument_token") == key:
                q = v
                break
        if not q or q.get("last_price") is None:
            return None
        ltt = _parse_ts(q.get("last_trade_time")) or _parse_ts(q.get("timestamp"))
        return {"price": q.get("last_price"), "prev_close": q.get("prev_close_price"),
                "as_of": int(ltt.timestamp()) if ltt else None, "source": "upstox"}
    except UpstoxError:
        return None
    except Exception:  # noqa: BLE001
        return None


if __name__ == "__main__":
    print(json.dumps(connection_test(), indent=2, default=str))
