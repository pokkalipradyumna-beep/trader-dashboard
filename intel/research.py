#!/usr/bin/env python3
"""Pre-recommendation research layer (H1 + H2).  Standard library only.

Turns the curated fundamentals + the EXISTING engine outputs (weekly verdict,
valuation, optional outlook/news) into:
  * the full EIGHT-POINT fundamental checklist, each metric tagged
    verified / unavailable / not_applicable  (missing data NEVER counts as pass);
  * a structured per-stock RESEARCH REPORT (business, financials, governance,
    valuation, peers, developments, +/- factors, risks, MISSING INFO, technical,
    final assessment) with source + reporting period + freshness;
  * a three-way TRANSPARENCY split: technical signal / fundamental quality /
    final classification, keeping CHART-ONLY separate from RESEARCHED;
  * a COVERAGE TRACKER over the whole universe.

Honesty guarantees:
  * No fabrication. A field that isn't in the curated data is reported
    `unavailable`, never guessed and never treated as passing.
  * This module READS the strategy engines; it never changes thresholds, EMA
    settings, scoring weights or the recommendation logic.
  * "Researched" requires real fundamental evidence; a bullish chart with no
    fundamental data is labelled CHART-ONLY, not a researched recommendation.
"""
from __future__ import annotations

import datetime as _dt
import json
import os

import quality

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

RESEARCH_VERSION = "research-v1.0"

# A stock may be called "fundamentally researched" (not chart-only) when enough
# of its APPLICABLE points carry real evidence: at least this fraction, and no
# fewer than this many points. Relative, so banks (fewer applicable points) are
# judged fairly. "Researched" means we have the evidence to judge it — it does
# NOT mean the stock passed; a researched stock can still FAIL quality.
RESEARCHED_FRACTION = 0.70
MIN_RESEARCHED_POINTS = 4
STALE_DAYS = 120   # curated fundamentals older than this are flagged stale

# Option A · Layer 1: SUPPLEMENTARY (Yahoo) data is an OVERLAY only. It raises
# coverage/availability and powers a per-stock supplementary view, but it NEVER
# makes a stock count as RESEARCHED (that needs verified/manual evidence) and it
# never feeds the quality gates or the recommendation path.
_SUPP = None


def _load_supplementary():
    global _SUPP
    if _SUPP is None:
        try:
            from intel.store import JsonFileStore
            _SUPP = JsonFileStore().get_fundamentals_fetch() or {}
        except Exception:  # noqa: BLE001 — absent file => no supplementary layer
            _SUPP = {}
    return _SUPP


def _supp_record(symbol):
    rec = (_load_supplementary().get("stocks") or {}).get(symbol.upper())
    return rec if (rec and rec.get("ok")) else None


# Option A · Layer 2: VERIFIED / official intake (data/manual/fundamentals_extra.json).
# These records carry a reliability tier. VERIFIED_FILING and RELIABLE records are
# real evidence and CAN make a stock RESEARCHED (judged by the same 8-point); a
# SUPPLEMENTARY intake row is treated as context only (never researched). This
# path feeds the RESEARCH layer only — it never touches quality.py / recommendations.
_EXTRA = None
_RESEARCHABLE_TIERS = ("VERIFIED_FILING", "RELIABLE")


def _load_extra():
    global _EXTRA
    if _EXTRA is None:
        import os
        path = os.path.join(ROOT, "data", "manual", "fundamentals_extra.json")
        try:
            with open(path, encoding="utf-8") as f:
                _EXTRA = (json.load(f) or {}).get("companies") or {}
        except Exception:  # noqa: BLE001
            _EXTRA = {}
    return _EXTRA


def _extra_record(symbol):
    """Return (fund_dict, reliability) for an intake record, or (None, None)."""
    rec = _load_extra().get(symbol.upper())
    if not rec:
        return None, None
    tier = (rec.get("_source") or {}).get("reliability") or "RELIABLE"
    return rec, tier


def is_researched(ep, qs_available):
    ap = ep.get("applicable") or 0
    we = ep.get("with_evidence") or 0
    return bool(qs_available and ap and we >= MIN_RESEARCHED_POINTS and (we / ap) >= RESEARCHED_FRACTION)


# ── helpers ───────────────────────────────────────────────────────────────────
def _has(f, *keys):
    return all(f.get(k) is not None for k in keys)


def _pledge(f):
    """Promoter pledge %, tolerant of both key spellings (curated `pledge_pct`
    vs intake `pledge`)."""
    v = f.get("pledge_pct")
    return v if v is not None else f.get("pledge")


# Sectors where a <50% promoter holding is normal (widely held / institution-owned),
# so it is NOT flagged as a governance concern.
_WIDELY_HELD = {"bank", "nbfc", "insurance", "capital_markets"}


def _metric(name, value, thresh=None, passed=None, unit="", available=True):
    return {"name": name, "value": value if available else None, "thresh": thresh,
            "pass": (bool(passed) if (available and passed is not None) else None),
            "unit": unit, "available": bool(available)}


def _point(n, title, status, metrics, assessment, note=None, applicable=True):
    return {"n": n, "title": title, "status": status, "applicable": applicable,
            "metrics": metrics, "assessment": assessment, "note": note}


# Businesses where an order book vs sales read is meaningful (point 6).
_ORDERBOOK_TYPES = {"capgoods", "infra", "construction", "defence", "engineering", "epc", "electricals"}
# Lenders are judged on bank-style metrics (ROE / asset quality / NIM), NOT on
# D/E or ROCE (leverage is their business). NBFCs share the bank branch here.
_BANK_LIKE = {"bank", "nbfc"}


def eight_point(symbol, fund, qscore=None):
    """Evaluate the 8-point checklist from curated fundamentals ONLY.
    `fund` is the companies[symbol] dict (or None). Missing => unavailable."""
    f = fund or {}
    is_bank = f.get("type") in _BANK_LIKE
    pts = []

    # 1 — Business model & competitive position (qualitative; curated text)
    bm, cp = f.get("business_model"), f.get("competitive_position")
    if bm or cp:
        pts.append(_point(1, "Business model & competitive position", "verified" if (bm and cp) else "partial",
                          [_metric("Business model", bm, available=bool(bm)),
                           _metric("Competitive position / moat", cp, available=bool(cp))],
                          bm or cp))
    else:
        pts.append(_point(1, "Business model & competitive position", "unavailable",
                          [_metric("Business model", None, available=False),
                           _metric("Competitive position / moat", None, available=False)],
                          "Not yet researched — needs the company's own description (annual report / investor presentation)."))

    # 2 — Capital efficiency (ROE & ROCE; banks: ROE & NIM)
    if is_bank:
        m2 = [_metric("ROE", f.get("roe"), ">=15", (f.get("roe") or 0) >= 15, "%", _has(f, "roe")),
              _metric("Net interest margin", f.get("nim"), ">=3", (f.get("nim") or 0) >= 3, "%", _has(f, "nim"))]
        st = "verified" if _has(f, "roe", "nim") else ("partial" if (_has(f, "roe") or _has(f, "nim")) else "unavailable")
        pts.append(_point(2, "ROE & net interest margin (bank)", st, m2, "Bank capital efficiency.", "ROCE not used for banks."))
    else:
        m2 = [_metric("ROE", f.get("roe"), ">=15", (f.get("roe") or 0) >= 15, "%", _has(f, "roe")),
              _metric("ROCE", f.get("roce"), ">=15", (f.get("roce") or 0) >= 15, "%", _has(f, "roce"))]
        st = "verified" if _has(f, "roe", "roce") else ("partial" if (_has(f, "roe") or _has(f, "roce")) else "unavailable")
        pts.append(_point(2, "ROE & ROCE", st, m2, "Capital-efficiency gates (>=15%)."))

    # 3 — Growth (non-bank: 3y revenue/net-profit/EPS; bank: deposit growth)
    if is_bank:
        m3 = [_metric("Deposit growth 3y", f.get("deposit_growth"), ">=10", (f.get("deposit_growth") or -99) >= 10, "%", _has(f, "deposit_growth"))]
        st3 = "verified" if _has(f, "deposit_growth") else "unavailable"
        pts.append(_point(3, "Deposit growth (bank)", st3, m3, "Franchise growth proxy for a bank.",
                          "Revenue/EPS CAGR not the right growth read for banks."))
    else:
        m3 = [_metric("Revenue CAGR 3y", f.get("rev_cagr"), ">=10", (f.get("rev_cagr") or -99) >= 10, "%", _has(f, "rev_cagr")),
              _metric("Net-profit CAGR 3y", f.get("profit_cagr"), ">=10", (f.get("profit_cagr") or -99) >= 10, "%", _has(f, "profit_cagr")),
              _metric("EPS CAGR 3y", f.get("eps_cagr"), ">=10", (f.get("eps_cagr") or -99) >= 10, "%", _has(f, "eps_cagr"))]
        avail3 = sum(x["available"] for x in m3)
        st3 = "verified" if avail3 == 3 else ("partial" if avail3 else "unavailable")
        note3 = None if _has(f, "eps_cagr") else "EPS growth not on file (only revenue & net-profit CAGR)."
        pts.append(_point(3, "3-year revenue, net-profit & EPS growth", st3, m3, "Growth gates (>=10% CAGR).", note3))

    # 4 — Balance-sheet safety (non-bank: D/E & interest coverage; bank: asset quality)
    if is_bank:
        m4 = [_metric("Gross NPA", f.get("gnpa"), "<=3", (f.get("gnpa") if f.get("gnpa") is not None else 99) <= 3, "%", _has(f, "gnpa")),
              _metric("Net NPA", f.get("nnpa"), "<=1", (f.get("nnpa") if f.get("nnpa") is not None else 99) <= 1, "%", _has(f, "nnpa"))]
        avail4 = sum(x["available"] for x in m4)
        st4 = "verified" if avail4 == 2 else ("partial" if avail4 else "unavailable")
        pts.append(_point(4, "Asset quality (bank: Gross/Net NPA)", st4, m4, "Loan-book health.",
                          "D/E & interest coverage are not meaningful for a bank."))
    else:
        m4 = [_metric("Debt / Equity", f.get("de"), "<=1.0", (f.get("de") if f.get("de") is not None else 99) <= 1.0, "", _has(f, "de")),
              _metric("Interest coverage", f.get("interest_coverage"), ">=3", (f.get("interest_coverage") or 0) >= 3, "x", _has(f, "interest_coverage"))]
        avail4 = sum(x["available"] for x in m4)
        st4 = "verified" if avail4 == 2 else ("partial" if avail4 else "unavailable")
        note4 = None if _has(f, "interest_coverage") else "Interest coverage not on file."
        pts.append(_point(4, "Debt/Equity & interest coverage", st4, m4, "Balance-sheet safety.", note4))

    # 5 — Operating cash flow & cash conversion (not meaningful for banks)
    if is_bank:
        pts.append(_point(5, "Operating cash flow & cash conversion", "not_applicable",
                          [_metric("Operating cash flow", None, available=False)],
                          "Cash-flow statement is not read this way for a bank (asset quality covers it).",
                          applicable=False))
    else:
        ocf = f.get("ocf_cr")
        cc = f.get("cash_conversion")
        fcf = f.get("fcf_positive")
        m5 = [_metric("Operating cash flow", ocf, ">0", (ocf or 0) > 0, "cr", ocf is not None),
              _metric("Cash conversion (OCF/EBITDA)", cc, ">=0.6", (cc or 0) >= 0.6, "x", cc is not None),
              _metric("Free cash flow", ("positive" if fcf else "negative") if fcf is not None else None, ">0", fcf, "", fcf is not None)]
        avail5 = sum(x["available"] for x in m5)
        st5 = "verified" if (ocf is not None and cc is not None) else ("partial" if avail5 else "unavailable")
        note5 = None if (ocf is not None and cc is not None) else "Only an FCF-positive flag on file; OCF value & cash-conversion ratio not yet captured."
        pts.append(_point(5, "Operating cash flow & cash conversion", st5, m5, "Earnings quality / cash backing.", note5))

    # 6 — Order book vs annual sales (only where relevant)
    applicable6 = (f.get("type") in _ORDERBOOK_TYPES) or (f.get("order_book_cr") is not None)
    if not applicable6:
        pts.append(_point(6, "Order book vs annual sales", "not_applicable",
                          [_metric("Order book / sales", None, available=False)],
                          "Not a meaningful metric for this business type.", applicable=False))
    else:
        ob = f.get("order_book_cr")
        obs = f.get("order_book_to_sales")
        m6 = [_metric("Order book", ob, None, None, "cr", ob is not None),
              _metric("Order book / annual sales", obs, ">=1.0", (obs or 0) >= 1.0, "x", obs is not None)]
        st6 = "verified" if obs is not None else ("partial" if ob is not None else "unavailable")
        pts.append(_point(6, "Order book vs annual sales", st6, m6,
                          "Revenue visibility for an order-driven business.",
                          None if obs is not None else "Order book not on file."))

    # 7 — Valuation
    m7 = [_metric("P/E", f.get("pe"), "<=35", (f.get("pe") if f.get("pe") is not None else 999) <= 35, "", _has(f, "pe")),
          _metric("P/B", f.get("pb"), ("<=3.5" if is_bank else "<=6"),
                  (f.get("pb") if f.get("pb") is not None else 999) <= (3.5 if is_bank else 6), "", _has(f, "pb"))]
    if not is_bank:
        ev = f.get("ev_ebitda")
        m7.append(_metric("EV/EBITDA", ev, "<=18", (ev or 999) <= 18, "x", ev is not None))
    avail7 = sum(x["available"] for x in m7)
    st7 = "verified" if _has(f, "pe", "pb") else ("partial" if avail7 else "unavailable")
    pts.append(_point(7, "Valuation", st7, m7, "Price vs fundamentals.",
                      f.get("flag") if f.get("flag") else None))

    # 8 — Promoter ownership, pledging & governance
    pledge = _pledge(f)
    gov = f.get("governance")
    prom = f.get("promoter")
    widely_held = f.get("type") in _WIDELY_HELD
    m8 = [_metric("Promoter holding", prom, (">=0 (widely held)" if widely_held else ">=50"),
                  (True if widely_held else (prom or 0) >= 50), "%", prom is not None),
          _metric("Promoter pledge", pledge, "~0", (pledge is not None and pledge <= 1), "%", pledge is not None),
          _metric("Governance review", gov, "clean", None, "", bool(gov))]
    gov_from_flag = _governance_from_flag(f.get("flag"))
    if gov_from_flag and not gov:
        m8[2] = _metric("Governance review", gov_from_flag, "clean", False, "", True)
    avail8 = sum(x["available"] for x in m8)
    st8 = "verified" if (prom is not None and pledge is not None and (gov or gov_from_flag)) else ("partial" if avail8 else "unavailable")
    note8 = None if pledge is not None else "Promoter pledge % not on file (treat as unknown, not zero)."
    pts.append(_point(8, "Promoter ownership, pledging & governance", st8, m8,
                      "Ownership alignment & governance.", note8))

    verified = sum(1 for p in pts if p["status"] == "verified" and p["applicable"])
    partial = sum(1 for p in pts if p["status"] == "partial" and p["applicable"])
    applicable = sum(1 for p in pts if p["applicable"])
    with_evidence = verified + partial
    missing = [p["title"] for p in pts if p["status"] == "unavailable" and p["applicable"]]
    return {"points": pts, "applicable": applicable, "verified": verified,
            "partial": partial, "with_evidence": with_evidence, "missing": missing}


def _governance_from_flag(flag):
    if not flag:
        return None
    low = flag.lower()
    hits = [w for w in ("governance", "pledge", "promoter", "related-party", "auditor",
                        "nbfc", "interest-capitalisation", "capitalisation") if w in low]
    return ("Flagged: " + flag) if hits else None


def governance_warnings(symbol, fund):
    f = fund or {}
    w = []
    g = _governance_from_flag(f.get("flag"))
    if g:
        w.append(g)
    prom = f.get("promoter")
    if prom is not None and f.get("type") not in _WIDELY_HELD and prom < 50:
        w.append("Promoter holding %.1f%% is below 50%% (less skin in the game)." % prom)
    pl = _pledge(f)
    if pl is not None and pl > 1:
        w.append("Promoter pledge %.1f%% of holding." % pl)
    if f.get("governance"):
        w.append(str(f["governance"]))
    return w


def _freshness(as_of):
    if not as_of:
        return {"as_of": None, "age_days": None, "stale": True}
    try:
        d = _dt.date.fromisoformat(as_of)
        age = (_dt.date.today() - d).days
        return {"as_of": as_of, "age_days": age, "stale": age > STALE_DAYS}
    except Exception:  # noqa: BLE001
        return {"as_of": as_of, "age_days": None, "stale": True}


# ── full per-stock research report (H2) ───────────────────────────────────────
def build_report(symbol, technical=None, valuation=None, outlook=None, news=None, peers=None):
    """Assemble the structured research report. `technical` is engine.compute()
    output (optional); valuation/outlook/news/peers are optional existing-engine
    outputs — each is marked UNAVAILABLE when not supplied (never fabricated)."""
    symU = symbol.upper()
    data = quality._load()
    fund = (data.get("companies") or {}).get(symU)
    qs = quality.score(symU)
    # reliability of the fundamentals driving this report
    if fund:
        src = data.get("source")
        fund_as_of = data.get("as_of")
        reliability = "RELIABLE"   # curated screener.in snapshot (not an official filing)
        source_url = None
    else:   # fall back to an official/reliable intake record (Layer 2)
        erec, etier = _extra_record(symU)
        if erec and etier in _RESEARCHABLE_TIERS:
            fund = erec
            meta = erec.get("_source") or {}
            src = meta.get("source_name") or meta.get("source_url") or "official/intake filing"
            fund_as_of = meta.get("retrieved_on")
            reliability = etier
            source_url = meta.get("source_url")
        else:
            src = data.get("source")
            fund_as_of = data.get("as_of")
            reliability = "UNAVAILABLE"
            source_url = None
    fresh = _freshness(fund_as_of)
    ep = eight_point(symU, fund, qs)
    gov_warn = governance_warnings(symU, fund)
    supp = _supp_record(symU)

    name = (fund or {}).get("name") or (qs.get("name") if qs.get("available") else None) or symU.replace(".NS", "")

    # positives / negatives / risks from what is actually known
    positives, negatives, risks, missing = [], [], [], list(ep["missing"])
    for p in ep["points"]:
        if not p["applicable"]:
            continue
        for m in p["metrics"]:
            if m["available"] and m["pass"] is True:
                positives.append("%s: %s%s (vs %s)" % (m["name"], m["value"], m["unit"], m["thresh"]))
            elif m["available"] and m["pass"] is False:
                negatives.append("%s: %s%s (needs %s)" % (m["name"], m["value"], m["unit"], m["thresh"]))
    for g in gov_warn:
        risks.append("Governance: " + g)
    if fresh["stale"]:
        risks.append("Fundamental data is stale or undated (as_of %s) — re-verify against latest filings." % fresh["as_of"])
    if (fund or {}).get("flag"):
        risks.append(fund["flag"])

    # ---- technical setup (read-only from the engine; never altered) ----
    tech_block = {"available": False, "note": "Technical context not supplied to the report."}
    tech_signal = None
    if technical:
        verdict = (technical.get("verdict") or {})
        tech_signal = verdict.get("action")
        tech_block = {"available": True,
                      "weekly_action": verdict.get("action"), "headline": verdict.get("headline"),
                      "signal_9_21": (technical.get("signal_9_21") or {}).get("regime"),
                      "signal_21_50": (technical.get("signal_21_50") or {}).get("regime"),
                      "confluence": technical.get("confluence"),
                      "price": technical.get("price"), "as_of": technical.get("as_of"),
                      "source": technical.get("source")}

    # ---- valuation (reuse valuation.py output if supplied) ----
    val_block = {"available": bool(valuation), "data": valuation} if valuation else {
        "available": False, "note": "Multi-model intrinsic value not supplied (see valuation engine)."}
    if qs.get("available"):
        val_block["weekly_engine_tag"] = qs.get("valuation")  # CHEAP/FAIR/EXPENSIVE

    # ---- three-way transparency split ----
    fundamental_quality = qs.get("quality") if qs.get("available") else "NO_DATA"
    completeness_pct = round(100 * ep["with_evidence"] / ep["applicable"]) if ep["applicable"] else 0
    # "researched" requires real fundamental evidence — from the curated file OR an
    # official/reliable intake record (both set `fund`). Supplementary never counts.
    researched = is_researched(ep, bool(fund))
    if not researched:
        classification = "CHART-ONLY" if tech_signal in ("BUY", "STRONG BUY", "HOLD") else "INSUFFICIENT RESEARCH"
        class_reason = ("Only %d/%d fundamental points carry evidence (need >= %d%% of applicable points) — "
                        "this is a chart observation, NOT a fundamentally-researched recommendation."
                        % (ep["with_evidence"], ep["applicable"], round(RESEARCHED_FRACTION * 100)))
    else:
        classification = "RESEARCHED"
        class_reason = ("%d/%d fundamental points researched; technical signal and fundamental quality shown separately below."
                        % (ep["with_evidence"], ep["applicable"]))

    final_assessment = {
        "technical_signal": tech_signal or "not supplied",
        "fundamental_quality": fundamental_quality,
        "research_completeness": "%d/%d points" % (ep["with_evidence"], ep["applicable"]),
        "research_completeness_pct": completeness_pct,
        "classification": classification,
        "reason": class_reason,
        "governance_warnings": gov_warn,
        "supplementary_metrics": (supp.get("metrics_present") if supp else 0),
        "note": "Technical signal, fundamental quality and research completeness are SEPARATE judgments. "
                "A bullish chart without fundamental research is never a researched recommendation. "
                "Supplementary (Yahoo) data, where shown, is unverified and NEVER upgrades this "
                "classification. Not investment advice.",
    }

    return {
        "symbol": symU, "name": name, "research_version": RESEARCH_VERSION,
        "generated_at": _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat(),
        "sources": {"fundamentals": src, "as_of": fresh["as_of"], "age_days": fresh["age_days"],
                    "stale": fresh["stale"], "reliability": reliability, "source_url": source_url,
                    "note": ("Official filing (VERIFIED) — linked source." if reliability == "VERIFIED_FILING"
                             else "Curated / reliable third-party (manual, periodic) — NOT an official filing, NOT live."
                             if reliability == "RELIABLE"
                             else "No curated fundamentals on file for this stock.")},
        "sections": {
            "business_overview": _section_business(fund, ep),
            "financial_health": _section_financials(ep),
            "management_governance": {"promoter": (fund or {}).get("promoter"),
                                      "pledge_pct": _pledge(fund or {}),
                                      "governance": (fund or {}).get("governance"),
                                      "warnings": gov_warn, "reliability": reliability,
                                      "available": bool((fund or {}).get("promoter") is not None or gov_warn),
                                      "missing": [] if _pledge(fund or {}) is not None else ["promoter pledge %", "board/auditor governance review"]},
            "valuation": val_block,
            "industry_peers": peers or {"available": False, "note": "Peer comparison not supplied — needs a peer set per sector."},
            "recent_developments": news or {"available": False, "note": "Recent filings/news not supplied to this report."},
            "positive_factors": positives,
            "negative_factors": negatives,
            "major_risks": risks,
            "missing_information": missing + ([] if tech_block["available"] else ["technical setup"]),
            "technical_setup": tech_block,
            "supplementary_data": _section_supplementary(supp),
            "final_assessment": final_assessment,
        },
        "eight_point": ep,
    }


def _section_supplementary(supp):
    """Layer 1 overlay for the report: the Yahoo metrics, each tagged
    SUPPLEMENTARY with its period. Explicitly NOT verified, never a gate input."""
    sup = _load_supplementary()
    if not supp:
        return {"available": False,
                "note": ("No supplementary data collected for this stock "
                         "(not covered by the Yahoo feed, or the Layer 1 scan has not run)."
                         if sup else "Layer 1 supplementary scan has not been run yet.")}
    metrics = []
    for key, m in (supp.get("metrics") or {}).items():
        metrics.append({"key": key, "value": m.get("value"), "unit": m.get("unit"),
                        "period": m.get("period"), "field": m.get("field")})
    metrics.sort(key=lambda x: x["key"])
    return {
        "available": True,
        "reliability": supp.get("reliability") or "SUPPLEMENTARY",
        "source": sup.get("provider"),
        "source_url": supp.get("source_url"),
        "retrieved_at": supp.get("retrieved_at"),
        "reporting_period": supp.get("period"),
        "metrics_present": supp.get("metrics_present", 0),
        "metrics": metrics,
        "caveats": sup.get("caveats") or [],
        "note": "SUPPLEMENTARY third-party data (Yahoo quoteSummary): delayed, unverified, "
                "not reconciled to official filings, not for redistribution. Shown for context "
                "only. It does NOT count as research and does NOT affect the 8-point checklist, "
                "the quality gates or any recommendation.",
    }


def _section_business(fund, ep):
    p1 = ep["points"][0]
    return {"business_model": (fund or {}).get("business_model"),
            "competitive_position": (fund or {}).get("competitive_position"),
            "type": (fund or {}).get("type"),
            "available": p1["status"] in ("verified", "partial"),
            "note": None if p1["status"] in ("verified", "partial")
            else "Business model not yet captured from filings."}


def _section_financials(ep):
    out = {}
    for n in (2, 3, 4, 5):
        p = ep["points"][n - 1]
        out[p["title"]] = {"status": p["status"],
                           "metrics": [m for m in p["metrics"]], "note": p["note"]}
    return out


# ── coverage tracker (Priority 4) ─────────────────────────────────────────────
def coverage_tracker(universe=None):
    data = quality._load()
    companies = data.get("companies") or {}
    fresh = _freshness(data.get("as_of"))
    if universe is None:
        universe = _load_universe()
    supp = _load_supplementary()
    supp_stocks = supp.get("stocks") or {}
    complete = partial = missing = stale = gov = 0
    supp_available = supp_only = truly_no_data = verified_intake = 0
    rows = []
    for sym in universe:
        fund = companies.get(sym)
        source_tier = "curated" if fund else None
        if not fund:   # fall back to a researchable official/reliable intake record
            erec, etier = _extra_record(sym)
            if erec and etier in _RESEARCHABLE_TIERS:
                fund, source_tier = erec, etier
        sr = supp_stocks.get(sym.upper())
        supp_n = sr.get("metrics_present", 0) if (sr and sr.get("ok")) else 0
        if supp_n:
            supp_available += 1
        if not fund:
            missing += 1
            if supp_n:
                supp_only += 1
            else:
                truly_no_data += 1
            rows.append({"symbol": sym, "status": "missing", "points": 0, "governance": False,
                         "supplementary_metrics": supp_n, "supplementary": bool(supp_n)})
            continue
        ep = eight_point(sym, fund)
        gw = governance_warnings(sym, fund)
        if gw:
            gov += 1
        if source_tier == "curated" and fresh["stale"]:
            stale += 1
        if is_researched(ep, True):
            complete += 1
            status = "complete"
        else:
            partial += 1
            status = "partial"
        if source_tier in _RESEARCHABLE_TIERS:
            verified_intake += 1
        rows.append({"symbol": sym, "status": status, "points": ep["with_evidence"],
                     "applicable": ep["applicable"], "governance": bool(gw),
                     "source": source_tier,
                     "supplementary_metrics": supp_n, "supplementary": bool(supp_n)})
    scanned = len(universe) - truly_no_data
    sc = supp.get("counts") or {}
    return {"generated_at": _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat(),
            "research_version": RESEARCH_VERSION,
            "universe_size": len(universe),
            "fundamentals_as_of": fresh["as_of"], "fundamentals_stale": fresh["stale"],
            "counts": {"complete": complete, "partial": partial, "missing": missing,
                       "stale": stale if fresh["stale"] else 0, "governance_warnings": gov,
                       # supplementary overlay (Layer 1) — never counts as researched
                       "supplementary": supp_only, "supplementary_total": supp_available,
                       # researched via official/reliable intake (Layer 2), subset of `complete`
                       "verified_intake": verified_intake,
                       "scanned": scanned, "no_data": truly_no_data},
            "coverage_pct": round(100.0 * scanned / len(universe)) if universe else 0,
            "supplementary": {
                "source": supp.get("provider"),
                "reliability": supp.get("reliability"),
                "as_of": supp.get("generated_at"),
                "failures": (supp.get("counts") or {}).get("failed"),
                "not_found": sc.get("not_found"), "feed_failures": sc.get("feed_failures"),
                "note": "SUPPLEMENTARY (Yahoo, unverified, delayed) — shown for context, "
                        "NEVER counted as researched and NEVER fed to the gates or recommendations.",
            } if supp else None,
            "researched_fraction": RESEARCHED_FRACTION,
            "rows": rows,
            "note": "Complete = >= %d%% of applicable 8-point checks carry VERIFIED/curated evidence "
                    "(min %d points). Missing = no curated fundamentals on file. Supplementary = "
                    "unverified Yahoo data only (never counted as researched). No data is ever treated as passing."
                    % (round(RESEARCHED_FRACTION * 100), MIN_RESEARCHED_POINTS)}


def _load_universe():
    for p in (os.path.join(ROOT, "data", "universe.json"),):
        try:
            with open(p, encoding="utf-8") as f:
                d = json.load(f)
            syms = d.get("symbols") or d.get("stocks") or (d if isinstance(d, list) else [])
            out = []
            for s in syms:
                out.append(s if isinstance(s, str) else (s.get("symbol") or s.get("t")))
            return [s for s in out if s]
        except Exception:  # noqa: BLE001
            continue
    return list((quality._load().get("companies") or {}).keys())


if __name__ == "__main__":
    import sys
    sym = sys.argv[1] if len(sys.argv) > 1 else "RELIANCE.NS"
    try:
        import engine
        tech = engine.compute(sym)
    except Exception:  # noqa: BLE001
        tech = None
    print(json.dumps(build_report(sym, technical=tech), indent=2, default=str))
