"""Tests for the pre-recommendation research layer (intel/research.py).

Focus: the HONESTY guarantees — missing data is never fabricated and never
treated as passing; chart-only is kept separate from researched; banks are
scored on bank metrics; the coverage tracker adds up.
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from intel import research as R  # noqa: E402
import quality  # noqa: E402


class TestEightPoint(unittest.TestCase):
    def test_covered_nonbank_has_eight_points(self):
        ep = R.eight_point("CUMMINSIND.NS", quality._load()["companies"]["CUMMINSIND.NS"])
        self.assertEqual(len(ep["points"]), 8)
        self.assertGreaterEqual(ep["with_evidence"], 4)

    def test_missing_fields_are_unavailable_not_pass(self):
        # EPS CAGR / interest coverage / OCF value are NOT in the curated data.
        ep = R.eight_point("CUMMINSIND.NS", quality._load()["companies"]["CUMMINSIND.NS"])
        flat = {m["name"]: m for p in ep["points"] for m in p["metrics"]}
        for missing_name in ("EPS CAGR 3y", "Interest coverage", "Operating cash flow"):
            self.assertIn(missing_name, flat)
            self.assertFalse(flat[missing_name]["available"])
            self.assertIsNone(flat[missing_name]["value"])     # never fabricated
            self.assertIsNone(flat[missing_name]["pass"])      # never "passing"

    def test_no_fundamentals_means_no_fabrication(self):
        ep = R.eight_point("TATAMOTORS.NS", None)
        for p in ep["points"]:
            for m in p["metrics"]:
                if m["name"] in ("Order book", "Order book / annual sales"):
                    continue  # not_applicable point still lists a placeholder
                self.assertFalse(m["available"])
                self.assertIsNone(m["value"])
                self.assertIsNone(m["pass"])
        self.assertEqual(ep["with_evidence"], 0)

    def test_bank_uses_bank_metrics(self):
        ep = R.eight_point("ICICIBANK.NS", quality._load()["companies"]["ICICIBANK.NS"])
        titles = [p["title"] for p in ep["points"]]
        self.assertTrue(any("net interest margin" in t.lower() for t in titles))
        self.assertTrue(any("NPA" in t for t in titles))
        self.assertTrue(any("Deposit growth" in t for t in titles))
        # OCF/cash-conversion is not applicable to a bank
        p5 = ep["points"][4]
        self.assertFalse(p5["applicable"])


class TestReport(unittest.TestCase):
    def test_researched_vs_chart_only(self):
        covered = R.build_report("CUMMINSIND.NS")
        self.assertEqual(covered["sections"]["final_assessment"]["classification"], "RESEARCHED")
        uncovered = R.build_report("TATAMOTORS.NS")
        self.assertIn(uncovered["sections"]["final_assessment"]["classification"],
                      ("CHART-ONLY", "INSUFFICIENT RESEARCH"))
        self.assertEqual(uncovered["sections"]["final_assessment"]["fundamental_quality"], "NO_DATA")

    def test_researched_is_not_the_same_as_pass(self):
        # Reliance is researched but FAILS the quality gate (ROE 9%).
        rep = R.build_report("RELIANCE.NS")
        fa = rep["sections"]["final_assessment"]
        self.assertEqual(fa["classification"], "RESEARCHED")
        self.assertEqual(fa["fundamental_quality"], "FAIL")

    def test_three_judgments_are_separate(self):
        fa = R.build_report("CUMMINSIND.NS")["sections"]["final_assessment"]
        for k in ("technical_signal", "fundamental_quality", "classification"):
            self.assertIn(k, fa)

    def test_missing_information_listed(self):
        rep = R.build_report("CUMMINSIND.NS")
        missing = rep["sections"]["missing_information"]
        # business model text isn't captured for anyone yet -> must be surfaced
        self.assertTrue(any("business" in m.lower() for m in missing))

    def test_governance_warning_surfaced(self):
        rep = R.build_report("ADANIPOWER.NS")
        self.assertTrue(rep["sections"]["final_assessment"]["governance_warnings"])
        clean = R.build_report("CUMMINSIND.NS")
        self.assertEqual(clean["sections"]["final_assessment"]["governance_warnings"], [])

    def test_technical_not_supplied_is_marked(self):
        rep = R.build_report("CUMMINSIND.NS", technical=None)
        self.assertFalse(rep["sections"]["technical_setup"]["available"])
        self.assertIn("technical setup", rep["sections"]["missing_information"])


class TestCoverage(unittest.TestCase):
    def test_counts_add_up(self):
        cov = R.coverage_tracker()
        c = cov["counts"]
        self.assertEqual(c["complete"] + c["partial"] + c["missing"], cov["universe_size"])

    def test_missing_matches_uncovered(self):
        cov = R.coverage_tracker()
        n_fund = len(quality._load()["companies"])
        self.assertEqual(cov["counts"]["missing"], cov["universe_size"] - n_fund)

    def test_governance_count_positive(self):
        self.assertGreater(R.coverage_tracker()["counts"]["governance_warnings"], 0)


if __name__ == "__main__":
    unittest.main()
