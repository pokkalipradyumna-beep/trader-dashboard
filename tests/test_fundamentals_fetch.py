"""Tests for Option A · Layer 1 — the SUPPLEMENTARY fundamentals fetch and its
overlay into the research coverage layer.

Focus: the HONESTY guarantees.
  * Units are normalised the way India reads them (D/E ratio, percents, ₹ crore).
  * Yahoo's YoY growth is NEVER stored as (or substituted for) 3-year CAGR.
  * Missing fields are omitted, never invented.
  * Everything is tagged SUPPLEMENTARY and NEVER upgrades a stock to RESEARCHED
    or feeds the quality gates / recommendations.
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import intel.fundamentals_fetch as F  # noqa: E402
from intel import research as R  # noqa: E402

_PROV = {"provider": F.PROVIDER, "reliability": F.RELIABILITY, "symbol": "TEST.NS",
         "source_url": "https://example/u", "retrieved_at": "2026-12-04T00:00:00+00:00",
         "modules": F.MODULES, "provider_note": F.PROVIDER_NOTE}


def _payload(fd=None, ks=None, sd=None):
    res = {"financialData": fd or {}, "defaultKeyStatistics": ks or {}, "summaryDetail": sd or {}}
    return {"quoteSummary": {"result": [res], "error": None}}


class TestParse(unittest.TestCase):
    def test_unit_normalisation(self):
        r = F.parse_quote_summary(dict(_PROV), _payload(
            fd={"returnOnEquity": {"raw": 0.25}, "debtToEquity": {"raw": 44.3},
                "operatingCashflow": {"raw": 1_860_580_000_000}},
            ks={"priceToBook": {"raw": 1.92}, "mostRecentQuarter": {"fmt": "2026-09-30"}},
            sd={"trailingPE": {"raw": 22.3}}))
        m = r["metrics"]
        self.assertTrue(r["ok"])
        self.assertEqual(r["period"], "2026-09-30")
        self.assertEqual(m["roe"]["value"], 25.0)          # fraction -> percent
        self.assertEqual(m["de"]["value"], 0.443)          # Yahoo percent -> ratio
        self.assertEqual(m["de"]["unit"], "x")
        self.assertEqual(m["ocf_cr"]["value"], 186058.0)   # rupees -> ₹ crore
        self.assertEqual(m["pe"]["value"], 22.3)
        self.assertEqual(r["reliability"], "SUPPLEMENTARY")

    def test_yoy_growth_is_never_cagr(self):
        r = F.parse_quote_summary(dict(_PROV), _payload(
            fd={"revenueGrowth": {"raw": 0.30}, "earningsGrowth": {"raw": 0.20}}))
        m = r["metrics"]
        self.assertEqual(m["rev_growth_yoy"]["value"], 30.0)
        self.assertIn("YoY", m["rev_growth_yoy"]["period"])
        # the CAGR gate keys must NOT be created from YoY data
        self.assertNotIn("rev_cagr", m)
        self.assertNotIn("profit_cagr", m)

    def test_missing_fields_are_omitted_not_invented(self):
        r = F.parse_quote_summary(dict(_PROV), _payload(fd={"returnOnEquity": {"raw": 0.1}}))
        m = r["metrics"]
        self.assertIn("roe", m)
        for absent in ("de", "pe", "pb", "ocf_cr", "ev_ebitda"):
            self.assertNotIn(absent, m)          # never defaulted to zero
        self.assertEqual(r["metrics_present"], 1)

    def test_raw_nulls_and_bools_ignored(self):
        r = F.parse_quote_summary(dict(_PROV), _payload(
            fd={"returnOnEquity": {}, "profitMargins": {"raw": None}, "currentRatio": True}))
        self.assertEqual(r["metrics"], {})       # {} / None / bool -> no metric

    def test_error_and_empty_payloads(self):
        self.assertFalse(F.parse_quote_summary(dict(_PROV), {"quoteSummary": {"result": []}})["ok"])
        self.assertFalse(F.parse_quote_summary(dict(_PROV),
                         {"quoteSummary": {"error": {"code": "x"}}})["ok"])


class TestResearchOverlay(unittest.TestCase):
    def setUp(self):
        self._saved = R._SUPP
        # A missing-fundamentals stock that only has supplementary data, plus one
        # unknown symbol with no supplementary at all.
        R._SUPP = {
            "provider": "yahoo-finance-quoteSummary", "reliability": "SUPPLEMENTARY",
            "generated_at": "2026-12-04T00:00:00+00:00",
            "counts": {"failed": 3, "not_found": 2, "feed_failures": 1},
            "caveats": ["x"],
            "stocks": {
                "DIXON.NS": {"ok": True, "metrics_present": 3, "retrieved_at": "2026-12-04T00:00:00+00:00",
                             "source_url": "u", "period": "2026-09-30", "reliability": "SUPPLEMENTARY",
                             "metrics": {"roe": {"value": 22.0, "unit": "%", "period": "TTM", "field": "f"},
                                         "pe": {"value": 60.0, "unit": "x", "period": "TTM", "field": "f"},
                                         "de": {"value": 0.3, "unit": "x", "period": "q", "field": "f"}}},
                "RELIANCE.NS": {"ok": True, "metrics_present": 1, "retrieved_at": "2026-12-04T00:00:00+00:00",
                                "source_url": "u", "period": "2026-09-30", "reliability": "SUPPLEMENTARY",
                                "metrics": {"roe": {"value": 9.0, "unit": "%", "period": "TTM", "field": "f"}}},
            },
        }

    def tearDown(self):
        R._SUPP = self._saved

    def test_coverage_counts_supplementary_without_changing_researched(self):
        cov = R.coverage_tracker()
        c = cov["counts"]
        # DIXON is a missing-fundamentals stock with supplementary data -> supplementary_only >= 1
        self.assertGreaterEqual(c["supplementary"], 1)
        self.assertGreaterEqual(c["supplementary_total"], 2)
        # the verified 'complete' count is untouched by supplementary data
        self.assertEqual(c["complete"], 24)
        self.assertIn("coverage_pct", cov)
        drow = [r for r in cov["rows"] if r["symbol"] == "DIXON.NS"][0]
        self.assertEqual(drow["status"], "missing")       # still NOT researched
        self.assertTrue(drow["supplementary"])
        self.assertEqual(drow["supplementary_metrics"], 3)

    def test_supplementary_only_stock_is_not_researched(self):
        rep = R.build_report("DIXON.NS")
        fa = rep["sections"]["final_assessment"]
        self.assertNotEqual(fa["classification"], "RESEARCHED")   # supp never researches
        self.assertEqual(fa["supplementary_metrics"], 3)
        sd = rep["sections"]["supplementary_data"]
        self.assertTrue(sd["available"])
        self.assertEqual(sd["reliability"], "SUPPLEMENTARY")
        self.assertEqual(sd["metrics_present"], 3)
        # the 8-point checklist carries NO evidence for a fundamentals-less stock
        self.assertEqual(rep["eight_point"]["with_evidence"], 0)

    def test_no_supplementary_record_is_honest(self):
        R._SUPP = {"provider": "p", "stocks": {}}
        sd = R.build_report("INFY.NS")["sections"]["supplementary_data"]
        self.assertFalse(sd["available"])


if __name__ == "__main__":
    unittest.main()
