#!/usr/bin/env python3
"""Option A · Layer 1 — SUPPLEMENTARY fundamentals fetch (Yahoo quoteSummary).

Standard library only. Reuses engine.py's READ-ONLY TLS context + User-Agent. It
does NOT touch the weekly-signal engine, quality.py, fundamentals.json, the
recommendation thresholds or any scoring weight. It only *collects* data.

Honesty rules (brief §2 / §4), enforced here:
  * Reliability tier of everything this module returns is SUPPLEMENTARY — a
    delayed, third-party, unverified, not-for-redistribution aggregate. It is
    NEVER labelled VERIFIED and must never be shown as an official filing.
  * A missing field stays None. Nothing is invented or defaulted to zero.
  * Yahoo's revenueGrowth / earningsGrowth are TRAILING ~1-year YoY figures, NOT
    the 3-year CAGR our gates use. They are stored under their own names
    (`rev_growth_yoy`, `earnings_growth_yoy`) and are NEVER substituted for the
    `rev_cagr` / `profit_cagr` gates. (brief: never silently substitute.)
  * Every metric carries value + unit + reporting period; the record carries the
    source URL, retrieval time and reliability tier (brief §4).

Units normalised to how India reads them:
  * ROE/ROA/margins/growth: Yahoo fraction × 100 → percent.
  * Debt/Equity: Yahoo reports a PERCENT (e.g. 44.3 = 0.44x) → ÷100 → ratio (x).
  * Cash-flow / EBITDA / revenue / debt / cash / market cap: rupees → ₹ crore (÷1e7).
"""
from __future__ import annotations

import datetime as _dt
import http.cookiejar
import json
import urllib.error
import urllib.parse
import urllib.request

import engine  # read-only reuse: _SSL_CTX, UA

PROVIDER = "yahoo-finance-quoteSummary"
RELIABILITY = "SUPPLEMENTARY"
PROVIDER_NOTE = ("Yahoo Finance quoteSummary — delayed, third-party aggregate, "
                 "partial NSE coverage, NOT licensed for redistribution and NOT "
                 "reconciled to official filings. Supplementary tier only.")
MODULES = "financialData,defaultKeyStatistics,summaryDetail"

CAVEATS = [
    "revenueGrowth / earningsGrowth are trailing ~1-year YoY, NOT 3-year CAGR — "
    "stored separately and never used for the CAGR gates.",
    "Debt/Equity converted from Yahoo's percent form to a ratio (x).",
    "Cash-flow, EBITDA, revenue, debt, cash and market cap converted rupees -> ₹ crore.",
    "Promoter holding & pledge are NOT available here (official shareholding "
    "filings only — Layer 2); Yahoo 'held % insiders' is a different measure and "
    "is deliberately not collected.",
]


def _now_iso():
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat()


def _raw(node):
    """Yahoo wraps numbers as {'raw':..,'fmt':..}; return the raw number or None."""
    if isinstance(node, dict):
        v = node.get("raw")
        return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None
    if isinstance(node, (int, float)) and not isinstance(node, bool):
        return node
    return None


def _pct(node):
    v = _raw(node)
    return round(v * 100, 2) if v is not None else None


def _cr(node):
    v = _raw(node)
    return round(v / 1e7, 2) if v is not None else None


def _num(node, nd=2):
    v = _raw(node)
    return round(v, nd) if v is not None else None


class YahooFundamentals:
    """Fetches quoteSummary with a cached crumb+cookie, refreshed on 401."""

    name = PROVIDER
    reliability = RELIABILITY
    provider_note = PROVIDER_NOTE

    def __init__(self):
        self._cj = http.cookiejar.CookieJar()
        self._opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self._cj))
        self._crumb = None

    # ---- low-level ----
    def _open(self, url, timeout=25):
        req = urllib.request.Request(url, headers={"User-Agent": engine.UA})
        with self._opener.open(req, timeout=timeout) as resp:
            return resp.getcode(), resp.read().decode("utf-8", "replace")

    def _ensure_crumb(self, force=False):
        if self._crumb and not force:
            return self._crumb
        # Seed the consent cookie first. fc.yahoo.com 404s but still sets the
        # cookie getcrumb needs; fall back to a quote page if that yields nothing.
        for seed in ("https://fc.yahoo.com",
                     "https://finance.yahoo.com/quote/RELIANCE.NS"):
            try:
                self._open(seed, timeout=15)
            except Exception:  # noqa: BLE001 — a 4xx still sets cookies
                pass
            if len(self._cj):
                break
        try:
            code, body = self._open("https://query1.finance.yahoo.com/v1/test/getcrumb")
        except Exception:  # noqa: BLE001
            self._crumb = None
            return None
        body = (body or "").strip()
        # A valid crumb is a short token, never HTML.
        if code == 200 and body and "<" not in body and len(body) < 40:
            self._crumb = body
        else:
            self._crumb = None
        return self._crumb

    def _request(self, symbol):
        """Return (status_code, parsed_json_or_None, url). Handles one crumb retry."""
        for attempt in range(2):
            crumb = self._ensure_crumb(force=(attempt == 1))
            if not crumb:
                return None, None, None
            url = ("https://query1.finance.yahoo.com/v10/finance/quoteSummary/"
                   + urllib.parse.quote(symbol)
                   + "?modules=" + MODULES + "&crumb=" + urllib.parse.quote(crumb))
            try:
                code, body = self._open(url)
                return code, json.loads(body), url
            except urllib.error.HTTPError as e:
                if e.code == 401 and attempt == 0:
                    self._crumb = None  # stale crumb — refresh and retry once
                    continue
                return e.code, None, url
            except Exception:  # noqa: BLE001 — network/TLS/parse
                return None, None, url
        return None, None, None

    # ---- public ----
    def fetch(self, symbol):
        """Return a provenanced SUPPLEMENTARY record. Never raises; failures are
        recorded, never fabricated."""
        retrieved = _now_iso()
        code, data, url = self._request(symbol)
        prov = {"provider": self.name, "reliability": self.reliability,
                "symbol": symbol, "source_url": url, "retrieved_at": retrieved,
                "modules": MODULES, "provider_note": self.provider_note}

        if data is None:
            if url is None:
                err = {"code": "feed_error", "message": "crumb/cookie unavailable"}
            elif code in (400, 404):
                err = {"code": "not_found", "http": code,
                       "message": "symbol not found on provider (renamed/delisted/unsupported)"}
            else:
                err = {"code": "feed_error", "http": code,
                       "message": ("HTTP %s" % code) if code else "feed error / parse failure"}
            return dict(prov, ok=False, error=err, period=None, metrics={}, metrics_present=0)

        return parse_quote_summary(prov, data)


def parse_quote_summary(prov, data):
    """Pure parser (no network) — turns a quoteSummary JSON dict into a
    provenanced SUPPLEMENTARY record. Testable in isolation."""
    qs = (data.get("quoteSummary") or {})
    if qs.get("error"):
        return dict(prov, ok=False,
                    error={"code": "provider_error", "message": str(qs["error"])[:160]},
                    period=None, metrics={}, metrics_present=0)
    res = qs.get("result") or []
    if not res:
        return dict(prov, ok=False, error={"code": "not_found", "message": "empty result"},
                    period=None, metrics={}, metrics_present=0)
    if True:
        r = res[0]
        fd = r.get("financialData") or {}
        ks = r.get("defaultKeyStatistics") or {}
        sd = r.get("summaryDetail") or {}

        # reporting period: Yahoo's most-recent-quarter date where present
        mrq = (ks.get("mostRecentQuarter") or {})
        period = mrq.get("fmt") if isinstance(mrq, dict) else None
        ttm = "TTM / latest reported (Yahoo)"

        def m(value, unit, field, period_label):
            # Only emit a metric when a value is actually present.
            return {"value": value, "unit": unit, "field": field,
                    "period": period_label} if value is not None else None

        candidates = {
            # capital efficiency
            "roe":                m(_pct(fd.get("returnOnEquity")), "%", "financialData.returnOnEquity", ttm),
            "roa":                m(_pct(fd.get("returnOnAssets")), "%", "financialData.returnOnAssets", ttm),
            # growth (YoY — NOT cagr; named distinctly on purpose)
            "rev_growth_yoy":     m(_pct(fd.get("revenueGrowth")), "%", "financialData.revenueGrowth", "YoY (TTM)"),
            "earnings_growth_yoy": m(_pct(fd.get("earningsGrowth")), "%", "financialData.earningsGrowth", "YoY (TTM)"),
            # margins
            "gross_margin":       m(_pct(fd.get("grossMargins")), "%", "financialData.grossMargins", ttm),
            "operating_margin":   m(_pct(fd.get("operatingMargins")), "%", "financialData.operatingMargins", ttm),
            "profit_margin":      m(_pct(fd.get("profitMargins")), "%", "financialData.profitMargins", ttm),
            # balance sheet
            "de":                 m((lambda v: round(v / 100.0, 3) if v is not None else None)(_raw(fd.get("debtToEquity"))),
                                    "x", "financialData.debtToEquity (÷100)", period or ttm),
            "current_ratio":      m(_num(fd.get("currentRatio")), "x", "financialData.currentRatio", period or ttm),
            "total_debt_cr":      m(_cr(fd.get("totalDebt")), "₹cr", "financialData.totalDebt", period or ttm),
            "total_cash_cr":      m(_cr(fd.get("totalCash")), "₹cr", "financialData.totalCash", period or ttm),
            # cash flow
            "ocf_cr":             m(_cr(fd.get("operatingCashflow")), "₹cr", "financialData.operatingCashflow", ttm),
            "fcf_cr":             m(_cr(fd.get("freeCashflow")), "₹cr", "financialData.freeCashflow", ttm),
            "ebitda_cr":          m(_cr(fd.get("ebitda")), "₹cr", "financialData.ebitda", ttm),
            "total_revenue_cr":   m(_cr(fd.get("totalRevenue")), "₹cr", "financialData.totalRevenue", ttm),
            # valuation
            "pe":                 m(_num(sd.get("trailingPE")), "x", "summaryDetail.trailingPE", ttm),
            "forward_pe":         m(_num(sd.get("forwardPE")), "x", "summaryDetail.forwardPE", "forward (Yahoo)"),
            "pb":                 m(_num(ks.get("priceToBook")), "x", "defaultKeyStatistics.priceToBook", period or ttm),
            "ps":                 m(_num(sd.get("priceToSalesTrailing12Months")), "x", "summaryDetail.priceToSalesTrailing12Months", ttm),
            "ev_ebitda":          m(_num(ks.get("enterpriseToEbitda")), "x", "defaultKeyStatistics.enterpriseToEbitda", ttm),
            "peg":                m(_num(ks.get("pegRatio")), "x", "defaultKeyStatistics.pegRatio", ttm),
            "eps_ttm":            m(_num(ks.get("trailingEps")), "₹", "defaultKeyStatistics.trailingEps", ttm),
            "book_value":         m(_num(ks.get("bookValue")), "₹", "defaultKeyStatistics.bookValue", period or ttm),
            "market_cap_cr":      m(_cr(sd.get("marketCap")), "₹cr", "summaryDetail.marketCap", "live (Yahoo)"),
            "dividend_yield":     m(_pct(sd.get("dividendYield")), "%", "summaryDetail.dividendYield", ttm),
        }
        metrics = {k: v for k, v in candidates.items() if v is not None}
        return dict(prov, ok=True, error=None, period=period,
                    metrics=metrics, metrics_present=len(metrics), caveats=CAVEATS)


if __name__ == "__main__":
    import sys
    s = YahooFundamentals()
    sym = sys.argv[1] if len(sys.argv) > 1 else "RELIANCE.NS"
    print(json.dumps(s.fetch(sym), indent=2, default=str))
