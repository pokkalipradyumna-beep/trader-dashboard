# INVESTOR — Stock Universe Research Audit

**Deliverable #1** of the "Complete Stock Universe Research Expansion" brief.
Prepared 2026-12-04. This is a decision document: it measures the real coverage
today, maps the best *legitimate* source for every metric, categorises the whole
universe, and recommends a collection approach. **No large data-collection system
has been built yet, and no paid API has been connected — awaiting your approval
(brief §7).**

---

## 0. Bottom line up front

- The universe is **201 unique stocks** (202 rows in `symbols.json`, one duplicate `HINDUNILVR.NS` removed).
- **Fundamental research exists for 24 / 201 (12%).** The other **177 have no fundamental record at all** — the manual template for them is empty (0 of 177 rows filled).
- The honesty machinery you asked for is **already built and correct**: missing data never counts as a pass, chart-only is kept separate from researched, and every stock is already audited. The gap is **data**, not logic.
- **There is no fundamentals fetcher in the codebase today.** `datasource.py` fetches *price history only*. All 24 fundamental records were typed by hand.
- **No free source gives all 15 metrics, verified, for 201 Indian stocks.** screener.in has no API and its terms forbid scraping (excluded per your rule). NSE is bot-protected. BSE XBRL is official and free but is quarterly financials only. Yahoo `quoteSummary` is broad but partial, delayed and not licensed for redistribution — supplementary only.
- **Recommendation:** a free, phased 3-layer pipeline (supplementary auto-fill → official-filing verification → manual qualitative) that can realistically bring **~150–180 stocks to a genuine "partially researched" state and a smaller core to "verified"**, without paid APIs or scraping. A paid licensed feed is the only route to *fully verified + complete + redistributable* coverage, and needs your budget approval.

---

## 1. Current coverage (measured, not estimated)

Numbers read live from `data/fundamentals_coverage.json`, `data/final_audit.json` and `fundamentals.json`.

### Price / technical data (already scanned)
From `final_audit.json` (201 stocks):

| Audit result | Count |
|---|---:|
| PASSED (validated data + completed strategy + fundamentals on file, not stale) | 10 |
| PASSED_WITH_WARNINGS (data/strategy ok, fundamentals insufficient or stale) | 61 |
| INSUFFICIENT_EVIDENCE (price data partial/awaiting, or no completed strategy) | 128 |
| FAILED_VALIDATION | 2 |

Trade candidates currently: **0** (the engine is not forcing BUYs — good).

### Fundamental data (the actual gap)
From `fundamentals_coverage.json` (`as_of` 2026-11-19, single screener.in manual snapshot):

| Fundamental category | Count |
|---|---:|
| EXCELLENT | 4 |
| GOOD | 11 |
| NEUTRAL | 7 |
| WEAK | 2 |
| **INSUFFICIENT_DATA (no / unclassified record)** | **177** |
| **Total** | **201** |

- **24 stocks** carry any fundamental record; **177 do not**.
- The 24 are classified into sector models; the **177 are all `UNCLASSIFIED`** (no sector model assigned), so no sector rules run on them.
- The snapshot is a **single manual source**, dated **2026-11-19** (≈15 days old). The source does **not record a per-metric reporting period** — only the snapshot date.

### The 24 stocks that have data
SUNPHARMA, EICHERMOT, CAPLIPOINT, AJANTPHARM, TCS, RELIANCE, IOC, APOLLOHOSP,
ICICIBANK, SBIN, HDFCBANK, NMDC, CUMMINSIND, MARUTI, M&M, COALINDIA, INFY,
ADANIPOWER, NATCOPHARM, IPCALAB, AUROPHARMA, JBCHEPHARM, BALKRISIND, JINDALSTEL.

---

## 2. What already exists (so we do not rebuild it)

| Component | File | Role |
|---|---|---|
| Fundamentals coverage engine | `intel/fundamentals.py` | Per-stock metric availability, validation (range checks), sector models, `INSUFFICIENT_DATA` gating. Missing ≠ zero. |
| Coverage scanner | `intel/scan_fundamentals.py` | Batch over 201 → `data/fundamentals_coverage.json`. No network. |
| Research layer (8-point) | `intel/research.py` | 8-point bank-aware checklist, CHART-ONLY vs RESEARCHED split, `coverage_tracker()`. Missing never passes. |
| Final audit | `intel/final_audit.py` | Combines price + strategy + fundamentals + news into one per-stock verdict. |
| Price data source | `intel/datasource.py` | **Price history only.** Full provenance. No fundamentals. |
| Manual intake | `intel/import_manual_fundamentals.py` + `data/manual/fundamentals_template.csv` | CSV path to hand-enter fundamentals (177 empty rows waiting). |

**Honesty guarantees already enforced** (verified in code): no fabrication, a
missing field is `unavailable` and never treated as passing, the engine is
read-only w.r.t. EMA/thresholds/weights, and a bullish chart with no fundamentals
is labelled CHART-ONLY, not a researched recommendation. **Nothing in the
expansion needs to weaken any of this.**

**The one missing piece:** a *fundamentals collection* layer. Everything
downstream of it already exists and is correct.

---

## 3. Metric-by-metric source availability (core finding)

For each metric the brief asks for: where the best **legitimate** value comes
from, and whether it can be collected **free and programmatically**. Reliability
tiers map to brief §4: **VERIFIED** (official filing) / **RELIABLE** (reputable
third party) / **SUPPLEMENTARY** (estimate/derived) / **UNAVAILABLE**.

| Metric | On file now | Best legitimate source | Free & programmatic? | Best achievable tier |
|---|---|---|---|---|
| Business model / revenue mix | text (few) | Annual report, investor presentation | No (PDF, manual) | VERIFIED (manual) |
| Industry & competitive position | text (few) | Annual report, rating-agency sector notes | No (manual) | RELIABLE (manual) |
| Revenue growth (3y) | 24 | BSE XBRL quarterly/annual results; Yahoo `incomeStatementHistory` | BSE: partial/heavy; Yahoo: yes | VERIFIED (BSE) / SUPPLEMENTARY (Yahoo) |
| Net-profit growth (3y) | 24 | BSE XBRL results; Yahoo | same | same |
| EPS growth | 0 (not captured) | BSE XBRL (EPS line); Yahoo `defaultKeyStatistics` | Yahoo: yes | SUPPLEMENTARY→VERIFIED |
| ROE / ROCE | 24 (ROE/ROCE), ROCE derived | Compute from filings; Yahoo gives ROE only | ROE: Yahoo yes; ROCE: must compute | RELIABLE (computed) |
| Debt/Equity | 24 | BSE balance sheet; Yahoo `financialData` | Yahoo: yes | VERIFIED/SUPPLEMENTARY |
| Interest coverage | 0 | Compute (EBIT ÷ interest) from P&L | Derived | RELIABLE (computed) |
| Operating cash flow / conversion | flag only | BSE cash-flow statement; Yahoo `cashflowStatementHistory` | Yahoo: partial | SUPPLEMENTARY→VERIFIED |
| Valuation P/E, P/B | 24 | Exchange (price) + filings (book/earnings); Yahoo | Yahoo: yes | RELIABLE |
| EV/EBITDA & other | few | Derived from mkt cap + net debt + EBITDA | Derived | RELIABLE |
| **Promoter shareholding** | 24 | **NSE/BSE shareholding-pattern filing (authoritative)** | BSE: yes (quarterly); not on Yahoo | VERIFIED (BSE/NSE) |
| **Promoter pledge %** | 0 | **NSE/BSE pledge disclosure** | BSE: yes; not on Yahoo | VERIFIED (BSE/NSE) |
| Management quality / governance | text (few) | Annual report, auditor notes, SEBI actions | No (manual) | manual judgement |
| Recent developments | news engine | Already have `intel/scan_news.py` (Yahoo headlines) + BSE/NSE announcements | partial | RELIABLE |
| Major risks | derived | From the above + governance flags | Derived | — |
| Peer comparison | not supplied | Needs a peer set per sector (derive from universe) | Derivable in-app | RELIABLE |
| Order book vs sales | 0 | Company results / investor presentation (no structured feed) | No (manual, order-driven sectors only) | manual |
| **Bank:** NIM, GNPA, NNPA, deposit growth, CAR | 3 banks | Bank quarterly results / RBI disclosures (BSE XBRL) | BSE: partial | VERIFIED/RELIABLE |

**Key takeaways**
1. **Yahoo `quoteSummary`** (modules `financialData`, `defaultKeyStatistics`, `incomeStatementHistory`, `balanceSheetHistory`, `cashflowStatementHistory`) covers the *bulk of the quantitative metrics* for most large/mid-cap `.NS` tickers — but as **SUPPLEMENTARY** data: delayed, coverage gaps (especially the newer/PSU/small names), and **not licensed for redistribution**.
2. **Promoter holding & pledge** — a core governance gate — are **not on Yahoo at all**. They come only from **exchange shareholding-pattern filings** (free on BSE, quarterly). This is the single most important *official* source to wire in.
3. **Order book, business model, governance** are irreducibly **manual/annual-report** work. No free feed produces them.

---

## 4. Universe categorised by sector & data requirements

The 201 stocks fall into these buckets. Sector models that **already exist** in
`fundamentals.py`: bank, pharma, it, auto, mining, metals, oil, power, hospital,
capgoods, conglomerate. The 177 uncovered stocks span **several sectors with no
model yet** — each needs its own applicable-metric set before research is honest.

| Sector bucket | ~Count | Model status | Special metrics needed |
|---|---:|---|---|
| Banks (public + private + SFB) | ~16 | ✅ exists | NIM, GNPA/NNPA, deposit growth, CAR; no D/E/ROCE |
| **NBFC / financiers** (Bajaj Fin, Chola, Shriram, Muthoot, SBICard, PFC, REC, IRFC, IREDA, PNBHSG, 360ONE) | ~12 | ❌ **new** | NIM/spread, GNPA, AUM growth, CAR; D/E not comparable |
| **Insurance** (HDFCLIFE, SBILIFE, ICICIPRULI, ICICIGI, LICI) | ~5 | ❌ **new** | VNB margin, embedded value, solvency ratio, combined ratio (GI) |
| **Capital markets / exchanges** (BSE, CDSL, ANGELONE) | ~3 | ❌ **new** | Platform revenue, take-rate, no inventory/D/E logic |
| IT services | ~11 | ✅ exists | EV/EBITDA, cash conversion |
| Pharma / hospital | ~24 | ✅ exists | EV/EBITDA, R&D, USFDA risk (manual) |
| Auto / auto-ancillary | ~16 | ✅ exists (auto) | — |
| Metals / mining | ~9 | ✅ exists | cyclicality flag |
| Oil & gas / PSU energy | ~7 | ✅ (oil/power) | govt-pricing flag |
| **FMCG / consumer staples** (HUL, ITC, Nestle, Dabur, Marico, Britannia, Colgate, VBL, UBL, Radico, Patanjali, PGHH, Tata Consumer) | ~14 | ❌ **new** | gross margin, volume growth, ad-spend, working capital |
| **Cement** (UltraTech, Ambuja, ACC, Shree, Dalmia, JK, Ramco) | ~7 | ❌ **new** | EBITDA/tonne, capacity utilisation |
| **Chemicals / agro** (SRF, PI, Deepak Nitrite, Aarti, Navin, UPL, Coromandel, Pidilite, Astral, Supreme, Solar, Tata Chem) | ~12 | ❌ **new** | capex cycle, specialty mix |
| **Capital goods / electricals / EMS** (Siemens, ABB, Havells, Polycab, KEI, Dixon, Kaynes, Crompton, Voltas, Thermax, CG Power, APL Apollo) | ~12 | ⚠️ capgoods exists; extend | order book, EMS margins |
| **Defence / shipbuilding** (HAL, BEL, BDL, Mazdock, Cochin Shipyard, Titagarh) | ~6 | ❌ **new** | order book vs sales (critical), execution |
| **Infra / EPC / transport** (L&T, IRB, GMR, RVNL, IRCTC, Adani Ports, Indigo) | ~7 | ❌ **new** | order book, concession life, load factor (aviation) |
| **Real estate** (DLF, Lodha, Godrej Prop, Oberoi, Phoenix, Prestige) | ~6 | ❌ **new** | pre-sales, net debt, embedded margin |
| **Retail / QSR / hotels** (Trent, DMart, Jubilant, Devyani, Indian Hotels, Titan, Page, Kalyan, PC Jeweller) | ~9 | ❌ **new** | SSSG, store count, RevPAR (hotels) |
| **New-age / internet** (Zomato, Paytm, Nykaa, Policybazaar) | ~4 | ❌ **new** | path-to-profit, contribution margin, GMV |
| **Power / renewables / utilities** (Tata Power, JSW Energy, NHPC, SJVN, Suzlon, Inox Wind, Adani Green/Power/Ensol/ATGL, NTPC, Powergrid) | ~12 | ⚠️ power exists; extend | capacity, PLF, tariff, PPA |
| Telecom (Bharti, Idea, Tata Comm) | ~3 | ❌ **new** | ARPU, subscriber growth, net debt |
| Conglomerate / holding / misc | remainder | ⚠️ | per-entity |

**Implication:** honest research for the 177 is **not just "fetch numbers"** — ~11
new sector models are needed so the right metrics are judged (e.g. an NBFC must
not be failed on D/E, an insurer has no P/E logic, a defence stock lives or dies
on order book). This is design work, not scraping.

---

## 5. Reliability framework (brief §4)

The storage already records value + source + `as_of` + freshness + validation
status. To meet §4 fully, add two fields per metric and a 4-tier label:

- `reporting_period` (e.g. "Q2 FY26" / "FY25") — **currently missing**; only snapshot date is kept.
- `retrieved_at` — exists in provenance; propagate to each metric.
- `reliability ∈ {VERIFIED, RELIABLE, SUPPLEMENTARY, UNAVAILABLE}` — exists conceptually (`validation`), formalise the 4 tiers.

Rule (unchanged from your brief): **SUPPLEMENTARY is never shown as VERIFIED, and
UNAVAILABLE never substitutes another metric.** The engine already fails closed;
this just labels *how good* each present value is.

---

## 6. The honest constraint (why "scan all 201" needs scoping)

Marking 201 stocks as "scanned" is trivial and worthless. **Genuine verified
coverage for all 15 metrics across 201 stocks from free sources is not
achievable.** Concretely:

- **screener.in** — the richest single source — has **no official API, and scraping is against its terms.** Excluded per your own rule (do not scrape prohibited sources).
- **NSE** website/APIs are **bot-protected** (cookie/session gating); automated bulk access is fragile and discouraged.
- **BSE** exposes **free XBRL** for quarterly/annual results and shareholding patterns — **official and usable**, but it is *financial-statement line items only* (revenue, profit, EPS, balance sheet, promoter holding/pledge). Ratios (ROCE, interest coverage, EV/EBITDA) must be **computed**; qualitative items are not there at all. Parsing XBRL across 201 companies × multiple periods is real engineering.
- **Yahoo `quoteSummary`** is the pragmatic bulk source for ratios, but is **delayed, partial (gaps on PSU/new/small caps), and not licensed for redistribution** → supplementary tier only.
- **Order book, business model, moat, governance** have **no free structured feed** anywhere — annual-report / investor-presentation manual work.

So the realistic, honest target is a **tiered** outcome, not "201 fully
researched."

---

## 7. Recommended collection approach (for your approval)

### ✅ Option A — Free, phased, legitimate pipeline (recommended)

A new `intel/fundamentals_fetch.py` + `intel/scan_fundamentals_fetch.py`, built on
the existing `store.py` patterns (resumable, cached, rate-limited, failure log),
in three layers:

1. **Layer 1 — Supplementary auto-fill (Yahoo `quoteSummary`).** One polite,
   cached, rate-limited pass over 201 tickers pulling ROE, margins, revenue/earnings
   growth, EPS, D/E, P/E, P/B, cash flow where available. **Every value tagged
   `SUPPLEMENTARY`, with source URL + retrieved date.** Resumable; failures logged;
   unchanged data not re-downloaded (ETag/as-of guard).
2. **Layer 2 — Official verification (BSE XBRL + shareholding filings).** For
   revenue/profit/EPS and **promoter holding + pledge**, pull the official BSE
   filing and, where it matches/overrides Layer 1, **upgrade the value to
   `VERIFIED` with the reporting period**. Promoter/pledge come *only* from here.
3. **Layer 3 — Qualitative (manual, assisted).** Business model, moat, governance,
   order book stay manual via the existing CSV/import path, prioritised by the
   stocks that pass Layers 1–2. Sector models for the ~11 new buckets (§4) are
   added here so metrics are judged correctly.

**Expected honest outcome:** ~150–180 stocks reach **"partially researched"**
(enough quantitative evidence to assess), a **core ~40–60 reach "verified"** on
the key gates, and the rest are explicitly **UNAVAILABLE** — never faked. The
coverage dashboard (brief §5) shows exactly this split per stock.

- **Cost: ₹0.** No paid API. No scraping of prohibited sources.
- **Effort:** meaningful (XBRL parsing + 11 sector models), but entirely within the existing architecture and honesty rules.

### Option B — Paid licensed data feed
The only route to **fully verified + complete + redistributable** coverage of all
201. Licensed Indian fundamental-data providers exist (annual-report / filings
aggregators) typically in the **tens of thousands to low-lakhs ₹/year** range
depending on redistribution rights and coverage depth. **I will not connect or
sign up for any paid API without your explicit approval and a confirmed budget,
per brief §2/§7.** If you want this, I will get you specific vendors, exact
pricing and licensing terms first.

### Option C — Stay manual, expand slowly
Keep hand-curating via the CSV template, prioritising the stocks closest to a buy
signal. Lowest effort, slowest coverage, highest per-stock confidence.

### What I will **not** do without your say-so
- Connect or pay for any API.
- Scrape screener.in or any source whose terms forbid it, or bypass NSE bot protection.
- Touch EMA calculations, trading rules, thresholds, scoring weights, or force BUYs as coverage rises.
- Change auth, portfolio, watchlist, alerts or the trading engine.

---

## 8. Proposed next steps (pending approval)

1. **You pick A / B / C** (I recommend **A**).
2. If A: I build Layer 1 (Yahoo supplementary) first, wire it into the existing
   coverage tracker + dashboard with the 4-tier reliability labels, run the full
   regression suite, and show you the *real* coverage jump — before touching
   Layer 2.
3. Then Layer 2 (BSE official verification, promoter/pledge) and the new sector
   models, in reviewable phases per the standing process (test → verify → commit →
   push → deploy → verify live → summarise → await approval).
4. Final report with actual coverage achieved, sources used, remaining gaps, test
   results, commit hash and Vercel deployment ID.

*Not investment advice. This document describes data-collection engineering and
coverage, not recommendations to buy or sell any security.*
