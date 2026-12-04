# INVESTOR — Recommendation Engine Audit

**Date:** 2026-12-04
**Scope:** Diagnostic only. No production, strategy, threshold, weight, gate, EMA or UI change was made. All findings verified against **live market data** pulled through the production engines on the audit date.
**Question put to the audit:** ~49 stocks match the "4/4 confluence" filter yet are recommended HOLD, not BUY/STRONG BUY. *Is the system making the correct decisions?*

## Bottom line

**Yes. The HOLD on all 49 is correct, intentional, and internally consistent.** It is not a bug, not a suppressed BUY, and not caused by fundamentals, valuation, risk filters, stale data, or two engines fighting each other.

The one thing worth the owner's attention is **a presentation nuance**, not a logic error: a card can show a green "4/4 bullish" confluence chip right next to a HOLD badge, which a fast reader could misread as "buy". The code already mitigates this (separated Technical/Quality/Final badges + an explicit "hold if owned, no fresh entry" line), so this is an optional clarity improvement, not a fix.

---

## 1. The complete decision path (raw data → recommendation)

The label shown on the **Home screener and the stock page** is produced entirely by the **weekly EMA 9/21/50 engine** (`engine.py`) plus the **fundamental quality scorer** (`quality.py`). Trace:

1. **Candles** — `engine.fetch_candles()` pulls weekly bars (Upstox primary, Yahoo fallback; identical bar shape, so the math is source-independent).
2. **EMAs** — EMA 9, 21, 50 over weekly closes.
3. **Weekly signal** — `engine._weekly_signal()` reads the **last _completed_ weekly candle** (the in-progress week is explicitly dropped) and emits a `verdict.action`:
   - `fresh_bull` (a **new** 9/21 golden cross this completed week) → **BUY** (headline "STRONG BUY…" if 21/50 is also up)
   - `fresh_bear` (new 9/21 death cross) → **SELL**
   - 9/21 merely **above**, no new cross → **HOLD** — *"9/21 uptrend intact (no fresh cross)"*
   - 9/21 below → **WAIT**
4. **Confluence tally** — `engine.confluence()` counts 4 independent votes: 9/21 above, 21/50 above, RSI > 50, MACD histogram ≥ 0. "4/4" = all four bullish. **This is a trend-alignment/momentum tally. It is never an input to the verdict.**
5. **Quality** — `quality.score()` returns PASS / NEAR / FAIL, or nothing (NOT RATED) for the 177 stocks outside the 24-name curated fundamentals set.
6. **Final category** — `server._category(verdict, quality)` combines them:

```
action BUY + quality FAIL              -> CHART-ONLY   (technical-only; buy blocked by fundamentals)
action BUY + STRONG headline + PASS/NEAR -> STRONG BUY
action BUY (otherwise)                  -> BUY
action HOLD                             -> HOLD      <-- the 49 land here
action SELL                             -> SELL
action WAIT                             -> WAIT
```

**The decisive line:** a BUY is only ever created by a **fresh 9/21 crossover**. Alignment — being *above* without a new cross — maps to HOLD before quality is even consulted. Confluence has no vote in this.

## 2. What "4/4 confluence" means — and the mislead risk

- **Definition (verified):** 4 of 4 of {9/21 above, 21/50 above, RSI>50, MACD≥0} are bullish. It describes a stock **already in an aligned uptrend**.
- **It is not a buy trigger.** By construction, a stock showing 4/4 confluence is in a mature uptrend — which is exactly the state that has **no fresh crossover**, hence HOLD. So "4/4 confluence → HOLD" is not a contradiction; it is the *expected* pairing.
- **Could it mislead?** The only realistic risk: the screener card renders a green `4/4 bullish` chip (`cardConf`) next to the HOLD badge. The app already counters this with (a) three separated badges — **Technical / Quality / Final**, (b) a per-card line *"Weekly uptrend intact — hold if owned, no fresh entry"*, and (c) a full stock-page rationale: *"bullish ALIGNMENT, not a new entry trigger — the weekly method classifies it HOLD."* Verified in `public/app.js` (`whyText`, `_classification_rationale`). Recommendation R1 below proposes making the chip itself self-explaining.

## 3. Audit of all 50 four-of-four-confluence stocks (live data)

50 stocks showed 4/4 confluence on the audit date (the brief's "~49"): **49 → HOLD, 1 → BUY**. The single BUY (Bharat Electronics) is the exception that confirms the rule — it had a **fresh 9/21 cross this week**, so it correctly became BUY (and its raw Technical badge reads STRONG BUY; Final is BUY because quality is NOT RATED, not PASS/NEAR).

| # | Stock | Conf | 9/21 | 21/50 | Fresh 9/21 cross? | Fundamental quality | Valuation | Final | Reason |
|--:|-------|------|------|-------|:-----------------:|---------------------|-----------|-------|--------|
| 1 | Bharat Electronics | 4/4 bullish | above | above | YES | NOT RATED | - | BUY | Fresh cross -> BUY (quality not rated, so not a quality-qualified STRONG BUY) |
| 2 | 360 ONE WAM | 4/4 bullish | above | above | no | NOT RATED | - | HOLD | Uptrend intact, no new weekly 9/21 cross -> HOLD |
| 3 | Adani Ports & SEZ | 4/4 bullish | above | above | no | NOT RATED | - | HOLD | Uptrend intact, no new weekly 9/21 cross -> HOLD |
| 4 | Angel One | 4/4 bullish | above | above | no | NOT RATED | - | HOLD | Uptrend intact, no new weekly 9/21 cross -> HOLD |
| 5 | Apollo Hospitals | 4/4 bullish | above | above | no | PASS 6/6 | EXPENSIVE | HOLD | Uptrend intact, no new weekly 9/21 cross -> HOLD |
| 6 | Aurobindo Pharma | 4/4 bullish | above | above | no | FAIL 4/6 | CHEAP | HOLD | Uptrend intact, no new weekly 9/21 cross -> HOLD |
| 7 | Axis Bank | 4/4 bullish | above | above | no | NOT RATED | - | HOLD | Uptrend intact, no new weekly 9/21 cross -> HOLD |
| 8 | Bajaj Holdings | 4/4 bullish | above | above | no | NOT RATED | - | HOLD | Uptrend intact, no new weekly 9/21 cross -> HOLD |
| 9 | Bajaj Finance | 4/4 bullish | above | above | no | NOT RATED | - | HOLD | Uptrend intact, no new weekly 9/21 cross -> HOLD |
| 10 | Bharti Airtel | 4/4 bullish | above | above | no | NOT RATED | - | HOLD | Uptrend intact, no new weekly 9/21 cross -> HOLD |
| 11 | Bosch | 4/4 bullish | above | above | no | NOT RATED | - | HOLD | Uptrend intact, no new weekly 9/21 cross -> HOLD |
| 12 | BSE | 4/4 bullish | above | above | no | NOT RATED | - | HOLD | Uptrend intact, no new weekly 9/21 cross -> HOLD |
| 13 | Cholamandalam Investment | 4/4 bullish | above | above | no | NOT RATED | - | HOLD | Uptrend intact, no new weekly 9/21 cross -> HOLD |
| 14 | Coforge | 4/4 bullish | above | above | no | NOT RATED | - | HOLD | Uptrend intact, no new weekly 9/21 cross -> HOLD |
| 15 | Divi's Laboratories | 4/4 bullish | above | above | no | NOT RATED | - | HOLD | Uptrend intact, no new weekly 9/21 cross -> HOLD |
| 16 | DLF | 4/4 bullish | above | above | no | NOT RATED | - | HOLD | Uptrend intact, no new weekly 9/21 cross -> HOLD |
| 17 | Dr Reddy's Laboratories | 4/4 bullish | above | above | no | NOT RATED | - | HOLD | Uptrend intact, no new weekly 9/21 cross -> HOLD |
| 18 | Eicher Motors | 4/4 bullish | above | above | no | PASS 6/6 | EXPENSIVE | HOLD | Uptrend intact, no new weekly 9/21 cross -> HOLD |
| 19 | Federal Bank | 4/4 bullish | above | above | no | NOT RATED | - | HOLD | Uptrend intact, no new weekly 9/21 cross -> HOLD |
| 20 | GAIL India | 4/4 bullish | above | above | no | NOT RATED | - | HOLD | Uptrend intact, no new weekly 9/21 cross -> HOLD |
| 21 | Glenmark Pharmaceuticals | 4/4 bullish | above | above | no | NOT RATED | - | HOLD | Uptrend intact, no new weekly 9/21 cross -> HOLD |
| 22 | Hindustan Aeronautics | 4/4 bullish | above | above | no | NOT RATED | - | HOLD | Uptrend intact, no new weekly 9/21 cross -> HOLD |
| 23 | Hero MotoCorp | 4/4 bullish | above | above | no | NOT RATED | - | HOLD | Uptrend intact, no new weekly 9/21 cross -> HOLD |
| 24 | ICICI Bank | 4/4 bullish | above | above | no | PASS 5/5 | CHEAP | HOLD | Uptrend intact, no new weekly 9/21 cross -> HOLD |
| 25 | IDFC First Bank | 4/4 bullish | above | above | no | NOT RATED | - | HOLD | Uptrend intact, no new weekly 9/21 cross -> HOLD |
| 26 | Indian Hotels | 4/4 bullish | above | above | no | NOT RATED | - | HOLD | Uptrend intact, no new weekly 9/21 cross -> HOLD |
| 27 | InterGlobe Aviation (Ind | 4/4 bullish | above | above | no | NOT RATED | - | HOLD | Uptrend intact, no new weekly 9/21 cross -> HOLD |
| 28 | JSW Steel | 4/4 bullish | above | above | no | NOT RATED | - | HOLD | Uptrend intact, no new weekly 9/21 cross -> HOLD |
| 29 | Kalyan Jewellers | 4/4 bullish | above | above | no | NOT RATED | - | HOLD | Uptrend intact, no new weekly 9/21 cross -> HOLD |
| 30 | Kotak Mahindra Bank | 4/4 bullish | above | above | no | NOT RATED | - | HOLD | Uptrend intact, no new weekly 9/21 cross -> HOLD |
| 31 | Laurus Labs | 4/4 bullish | above | above | no | NOT RATED | - | HOLD | Uptrend intact, no new weekly 9/21 cross -> HOLD |
| 32 | Macrotech Developers (Lo | 4/4 bullish | above | above | no | NOT RATED | - | HOLD | Uptrend intact, no new weekly 9/21 cross -> HOLD |
| 33 | Larsen & Toubro | 4/4 bullish | above | above | no | NOT RATED | - | HOLD | Uptrend intact, no new weekly 9/21 cross -> HOLD |
| 34 | Mankind Pharma | 4/4 bullish | above | above | no | NOT RATED | - | HOLD | Uptrend intact, no new weekly 9/21 cross -> HOLD |
| 35 | Marico | 4/4 bullish | above | above | no | NOT RATED | - | HOLD | Uptrend intact, no new weekly 9/21 cross -> HOLD |
| 36 | Navin Fluorine | 4/4 bullish | above | above | no | NOT RATED | - | HOLD | Uptrend intact, no new weekly 9/21 cross -> HOLD |
| 37 | Oberoi Realty | 4/4 bullish | above | above | no | NOT RATED | - | HOLD | Uptrend intact, no new weekly 9/21 cross -> HOLD |
| 38 | PC Jeweller | 4/4 bullish | above | above | no | NOT RATED | - | HOLD | Uptrend intact, no new weekly 9/21 cross -> HOLD |
| 39 | Persistent Systems | 4/4 bullish | above | above | no | NOT RATED | - | HOLD | Uptrend intact, no new weekly 9/21 cross -> HOLD |
| 40 | Phoenix Mills | 4/4 bullish | above | above | no | NOT RATED | - | HOLD | Uptrend intact, no new weekly 9/21 cross -> HOLD |
| 41 | Punjab National Bank | 4/4 bullish | above | above | no | NOT RATED | - | HOLD | Uptrend intact, no new weekly 9/21 cross -> HOLD |
| 42 | Prestige Estates | 4/4 bullish | above | above | no | NOT RATED | - | HOLD | Uptrend intact, no new weekly 9/21 cross -> HOLD |
| 43 | State Bank of India | 4/4 bullish | above | above | no | PASS 4/4 | CHEAP | HOLD | Uptrend intact, no new weekly 9/21 cross -> HOLD |
| 44 | Sona BLW Precision | 4/4 bullish | above | above | no | NOT RATED | - | HOLD | Uptrend intact, no new weekly 9/21 cross -> HOLD |
| 45 | Sun Pharmaceutical | 4/4 bullish | above | above | no | PASS 6/6 | FAIR | HOLD | Uptrend intact, no new weekly 9/21 cross -> HOLD |
| 46 | Tech Mahindra | 4/4 bullish | above | above | no | NOT RATED | - | HOLD | Uptrend intact, no new weekly 9/21 cross -> HOLD |
| 47 | TVS Motor Company | 4/4 bullish | above | above | no | NOT RATED | - | HOLD | Uptrend intact, no new weekly 9/21 cross -> HOLD |
| 48 | UltraTech Cement | 4/4 bullish | above | above | no | NOT RATED | - | HOLD | Uptrend intact, no new weekly 9/21 cross -> HOLD |
| 49 | Union Bank of India | 4/4 bullish | above | above | no | NOT RATED | - | HOLD | Uptrend intact, no new weekly 9/21 cross -> HOLD |
| 50 | UNO Minda | 4/4 bullish | above | above | no | NOT RATED | - | HOLD | Uptrend intact, no new weekly 9/21 cross -> HOLD |

### 7-bucket categorization (per the brief)

| Bucket | Count | Which |
|--------|------:|-------|
| **Correctly-classified HOLD** | **49** | every HOLD row above — aligned uptrend, no fresh cross |
| Genuinely should be BUY (wrongly held) | **0** | none has a fresh 9/21 cross |
| Genuinely should be STRONG BUY | **0** | none has a fresh cross |
| Held back only by fundamentals | **0** | HOLD is set by the *technical* state before quality; see note |
| Held back only by valuation/risk | **0** | valuation only caps STRONG→BUY; it never creates a HOLD |
| Insufficient / stale data | **0** | all 50 have fresh, validated weekly history |
| Calc / implementation errors | **0** | logic is internally consistent and reproduced exactly |

**Note on fundamentals/valuation:** none of the 49 is "blocked" by fundamentals or valuation — their HOLD is purely the no-fresh-cross technical state. Among them 5 pass quality (ICICI, SBI, Sun Pharma, Eicher, Apollo), 1 fails (Aurobindo), 43 are NOT RATED. If any of these had a fresh cross, quality/valuation would then shape the label (BUY vs STRONG BUY vs CHART-ONLY) — but that path is not active for any of them today.

## 4. Recommendation-suppression investigation

| Suspected cause | Finding |
|---|---|
| Over-restrictive BUY threshold | **No.** The BUY trigger is "fresh weekly 9/21 cross" — the definition of the method, not an extra hurdle. |
| NOT RATED mishandled | **No — handled correctly.** NOT RATED does **not** block a BUY: fresh-cross NOT-RATED stocks *do* become BUY (e.g. BEL, ABB, NHPC today). NOT RATED only withholds the *quality-qualified STRONG BUY* label. |
| Missing data treated as fail | **No.** NOT RATED ≠ FAIL; missing fundamentals are never scored as a pass or a fail. |
| Two engines conflicting | **No.** Three engines exist and are shown **separately, never merged**: the weekly 9/21/50 engine (drives the screener/stock-page label), the Phase-4 daily `recommend.py` (config-driven, its own HOLD = "existing long, no fresh entry"), and `multisignal.py`. The 49 HOLDs come solely from the weekly engine. |
| Screener vs stock-page disagree | **No.** Both read the *same* `engine.compute()` verdict through the same `_category()` / rationale helpers — they cannot diverge. Verified. |
| Stale / in-progress candle firing | **No — correctly guarded.** `_weekly_signal()` drops the current in-progress week and signals only on the last *completed* candle, preventing a half-formed cross from triggering early. |

## 5. The six named examples (live verification)

| Stock | Confluence | 9/21 | 21/50 | Fresh cross | Quality | Technical | **Final** | Correct? |
|-------|-----------|------|-------|-------------|---------|-----------|-----------|----------|
| ICICI Bank | 4/4 bullish | above | above | no | PASS 5/5 | HOLD | **HOLD** | ✅ aligned uptrend, no new cross |
| State Bank of India | 4/4 bullish | above | above | no | PASS 4/4 | HOLD | **HOLD** | ✅ |
| Sun Pharma | 4/4 bullish | above | above | no | PASS 6/6 | HOLD | **HOLD** | ✅ |
| Apollo Hospitals | 4/4 bullish | above | above | no | PASS 6/6 (EXPENSIVE) | HOLD | **HOLD** | ✅ |
| Eicher Motors | 4/4 bullish | above | above | no | PASS 6/6 (EXPENSIVE) | HOLD | **HOLD** | ✅ |
| **Jindal Steel** | **3/4** bullish | above | above | no | FAIL 1/6 | HOLD | **HOLD** | ✅ — see below |

**Jindal Steel — important correction.** The brief states Jindal shows *STRONG BUY despite failing fundamentals (1/6)*. **On the audit date Jindal is HOLD, not STRONG BUY** (3/4 confluence, no fresh cross, quality FAIL 1/6). The STRONG-BUY-despite-FAIL scenario the brief describes is the **CHART-ONLY path**, which is real and intentional: when a quality-failing stock gets a fresh 9/21 cross inside a 21/50 uptrend, its **raw Technical badge shows "STRONG BUY"** while the **Final recommendation is CHART-ONLY** (buy explicitly blocked by fundamentals), and `is_strong_buy` is false. The owner most likely saw the *Technical* badge on a week when Jindal had a fresh cross. This is working as designed — the fundamentals gate does exactly what the production audit asked for (a GATE, not a cap). Today the live example of this path is **Infosys** (fresh cross + quality FAIL 4/6 → CHART-ONLY). The UI labels this path clearly ("technical only"; a dedicated "Technical Opportunities (chart-only)" section).

## 6. Genuine bugs vs. intentional rules

- **Genuine implementation bugs found: 0.** The live run reproduced the engine logic exactly; every one of the 50 classifications is explained by the documented rules.
- **Intentional rules confirmed working:** fresh-cross-only BUY trigger; completed-candle guard; quality as a GATE (CHART-ONLY) not a silent override; NOT RATED permissive for BUY but not for STRONG BUY; valuation/reversal caps; three engines kept separate.
- **Over-restrictive rule? One judgment call, not a defect:** the method issues BUY **only on the week of the cross** (`fresh_bull` is a single-candle event). A user who wants to enter an *established but still-young* uptrend a week or two after the cross sees only HOLD. This is faithful to the stated weekly method, but it is the sole place where "accuracy vs. actionability" could be revisited — see R2 (optional, needs owner approval as a strategy change).

## 7. Recommended improvements (for owner review — none applied)

| # | Change | Type | Expected impact | Risk |
|---|--------|------|-----------------|------|
| **R1** | Make the `4/4 bullish` confluence chip self-labelling on HOLD cards — e.g. tooltip/subtitle "trend aligned — not a fresh entry". | UI-only, no strategy change | Removes the one remaining mislead vector; zero effect on any recommendation. | Negligible. Safe to ship. |
| **R2** | *(Optional, strategy)* Add a distinct, clearly-labelled "recent cross (last N weeks)" state between fresh-BUY and HOLD, so a just-past cross is visible without being called BUY. | **Strategy change — needs explicit approval** | More actionable without loosening the BUY trigger. | Changes behaviour; must be backtested; do **not** apply without sign-off. |
| **R3** | Add Yahoo symbol aliases for the 2 renamed tickers (ZOMATO→ETERNAL, LTIM→LTIMINDTREE) so they stop erroring in scans. | Data hygiene | 2 more stocks covered. | Low; unrelated to recommendations. |

**Counts for the record:** correctly-classified HOLD = **49**; stocks that should be BUY but are held = **0**; stocks that should be STRONG BUY but are held = **0**; genuine bugs = **0**.

**Conclusion:** accuracy is intact. The system is correctly distinguishing *trend alignment* (HOLD) from a *fresh entry trigger* (BUY/STRONG BUY), exactly as the quality-first weekly method intends. No strategy change is required to be correct; R1 is the only recommended (safe, UI-only) improvement. Nothing was deployed or modified pending your review.
