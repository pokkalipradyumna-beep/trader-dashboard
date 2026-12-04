"""Tests for Option A · Layer 2 — sector models + VERIFIED official intake.

Honesty focus:
  * Every universe stock is classified by sector (no UNCLASSIFIED left).
  * New sector models judge on the right metrics (NBFC/insurance not on D/E).
  * The intake carries a reliability tier; VERIFIED_FILING needs a filing URL.
  * VERIFIED/RELIABLE intake CAN make a stock RESEARCHED; SUPPLEMENTARY cannot.
  * Promoter pledge is read whichever key spelling is used; widely-held sectors
    are not flagged for a <50% promoter holding.
  * None of this touches quality.py / the recommendation path.
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from intel import fundamentals as fd  # noqa: E402
from intel import research as R  # noqa: E402
from intel.import_manual_fundamentals import import_rows  # noqa: E402
from intel.scan_universe import _load_universe  # noqa: E402


class TestSectorModels(unittest.TestCase):
    def test_every_universe_stock_is_classified(self):
        sectors = fd._load_sectors()
        uni = [s for s, _ in _load_universe()]
        self.assertEqual(len(uni), 201)
        unclassified = [s for s in uni if sectors.get(s) not in fd.SECTOR_MODELS]
        self.assertEqual(unclassified, [], "every stock must map to a known sector model")

    def test_lenders_not_judged_on_debt_equity(self):
        self.assertNotIn("de", fd.SECTOR_MODELS["nbfc"])
        self.assertNotIn("roce", fd.SECTOR_MODELS["nbfc"])
        self.assertIn("gnpa", fd.SECTOR_MODELS["nbfc"])
        self.assertNotIn("de", fd.SECTOR_MODELS["insurance"])
        self.assertIn("solvency_ratio", fd.SECTOR_MODELS["insurance"])
        self.assertNotIn("de", fd.SECTOR_MODELS["capital_markets"])

    def test_order_book_sectors(self):
        for s in ("defence", "infra", "electricals", "capgoods"):
            self.assertIn("order_book_cr", fd.SECTOR_MODELS[s])

    def test_sector_hint_classifies_record_less_stock(self):
        # no fundamentals record, but a sector hint -> model is set, still no data
        import datetime as dt
        r = fd.analyse_stock("DIXON.NS", None, None, dt.date.today(), sector_hint="electricals")
        self.assertEqual(r["sector_model"], "electricals")
        self.assertEqual(r["category"], "INSUFFICIENT_DATA")   # classified, but no data to judge

    def test_build_tags_reliability(self):
        uni = [("RELIANCE.NS", "Reliance"), ("DIXON.NS", "Dixon")]
        doc = {"as_of": "2026-11-19", "companies": {"RELIANCE.NS": {"type": "conglomerate", "roe": 9}}}
        recs = fd.build(uni, doc, sectors={"RELIANCE.NS": "conglomerate", "DIXON.NS": "electricals"})
        self.assertEqual(recs["RELIANCE.NS"]["reliability"], "RELIABLE")
        self.assertEqual(recs["DIXON.NS"]["reliability"], "UNAVAILABLE")
        self.assertEqual(recs["DIXON.NS"]["sector_model"], "electricals")


class TestIntakeReliability(unittest.TestCase):
    def setUp(self):
        self.uni = {s for s, _ in _load_universe()}
        self.prim = {"RELIANCE.NS"}

    def test_verified_filing_requires_url(self):
        rows = [{"symbol": "HAVELLS.NS", "name": "Havells", "sector_model": "electricals",
                 "reliability": "VERIFIED_FILING", "roe": "19",
                 "source_name": "BSE", "period": "FY25", "retrieved_on": "2026-12-04"}]
        comp, rej, _ = import_rows(rows, self.uni, self.prim)
        self.assertNotIn("HAVELLS.NS", comp)
        self.assertIn("source_url", rej[0]["reason"])

    def test_bad_reliability_rejected(self):
        rows = [{"symbol": "KEI.NS", "name": "KEI", "sector_model": "electricals",
                 "reliability": "RUMOUR", "roe": "20",
                 "source_name": "x", "period": "FY25", "retrieved_on": "2026-12-04"}]
        comp, rej, _ = import_rows(rows, self.uni, self.prim)
        self.assertNotIn("KEI.NS", comp)

    def test_valid_verified_row_keeps_tier_and_pledge(self):
        rows = [{"symbol": "HAVELLS.NS", "name": "Havells", "sector_model": "electricals",
                 "reliability": "VERIFIED_FILING", "roe": "19", "promoter": "59.4", "pledge": "0",
                 "source_url": "https://nseindia.com/f/1", "period": "Q2 FY26", "retrieved_on": "2026-12-04"}]
        comp, rej, _ = import_rows(rows, self.uni, self.prim)
        self.assertIn("HAVELLS.NS", comp, rej)
        self.assertEqual(comp["HAVELLS.NS"]["_source"]["reliability"], "VERIFIED_FILING")
        self.assertEqual(comp["HAVELLS.NS"]["pledge"], 0)

    def test_blank_reliability_defaults_reliable(self):
        rows = [{"symbol": "KEI.NS", "name": "KEI", "sector_model": "electricals",
                 "roe": "20", "source_name": "AR", "period": "FY25", "retrieved_on": "2026-12-04"}]
        comp, _, _ = import_rows(rows, self.uni, self.prim)
        self.assertEqual(comp["KEI.NS"]["_source"]["reliability"], "RELIABLE")


class TestResearchIntakeOverlay(unittest.TestCase):
    def tearDown(self):
        R._EXTRA = None   # reset cache

    def _set(self, tier):
        R._EXTRA = {"HAVELLS.NS": {"name": "Havells", "type": "electricals", "roe": 19, "roce": 22,
                    "rev_cagr": 14, "profit_cagr": 16, "de": 0.05, "fcf_positive": True, "pe": 60,
                    "pb": 11, "promoter": 59.4, "pledge": 0, "order_book_cr": 5000,
                    "_source": {"source_name": "BSE XBRL", "source_url": "https://bse/x",
                                "period": "Q2 FY26", "retrieved_on": "2026-12-04", "reliability": tier}}}

    def test_verified_intake_makes_researched(self):
        self._set("VERIFIED_FILING")
        rep = R.build_report("HAVELLS.NS")
        self.assertEqual(rep["sections"]["final_assessment"]["classification"], "RESEARCHED")
        self.assertEqual(rep["sources"]["reliability"], "VERIFIED_FILING")
        self.assertEqual(rep["sources"]["source_url"], "https://bse/x")
        self.assertEqual(rep["sections"]["management_governance"]["pledge_pct"], 0)

    def test_supplementary_intake_never_researched(self):
        self._set("SUPPLEMENTARY")
        rep = R.build_report("HAVELLS.NS")
        self.assertNotEqual(rep["sections"]["final_assessment"]["classification"], "RESEARCHED")

    def test_coverage_counts_verified_intake_separately(self):
        self._set("VERIFIED_FILING")
        cov = R.coverage_tracker()
        self.assertGreaterEqual(cov["counts"]["verified_intake"], 1)
        row = [r for r in cov["rows"] if r["symbol"] == "HAVELLS.NS"][0]
        self.assertEqual(row["status"], "complete")
        self.assertEqual(row["source"], "VERIFIED_FILING")

    def test_electricals_order_book_point_applicable(self):
        self._set("VERIFIED_FILING")
        ep = R.eight_point("HAVELLS.NS", R._EXTRA["HAVELLS.NS"])
        p6 = [p for p in ep["points"] if p["n"] == 6][0]
        self.assertTrue(p6["applicable"])

    def test_nbfc_uses_bank_branch_not_debt_equity(self):
        nbfc = {"type": "nbfc", "roe": 20, "gnpa": 1.2, "nnpa": 0.4, "nim": 7.0,
                "promoter": 55, "pe": 25, "pb": 4}
        ep = R.eight_point("BAJFINANCE.NS", nbfc)
        titles = [p["title"] for p in ep["points"]]
        # bank-style asset-quality point, not the generic D/E point
        self.assertTrue(any("Asset quality" in t for t in titles))

    def test_widely_held_promoter_not_flagged(self):
        # an NBFC with <50% promoter should NOT get a governance warning for it
        w = R.governance_warnings("HDFCLIFE.NS", {"type": "insurance", "promoter": 30})
        self.assertEqual([x for x in w if "below 50" in x], [])
        # but a normal industrial with 30% promoter SHOULD be flagged
        w2 = R.governance_warnings("X.NS", {"type": "electricals", "promoter": 30})
        self.assertTrue(any("below 50" in x for x in w2))


if __name__ == "__main__":
    unittest.main()
