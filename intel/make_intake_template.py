"""Regenerate data/manual/fundamentals_template.csv for the VERIFIED official
intake (Option A Layer 2).

One row per universe stock that is NOT already in fundamentals.json, with `name`
and `sector_model` PRE-FILLED from data/sectors.json so filling the file is just
pasting numbers + the official source. Columns cover every metric in
fundamentals.METRICS plus a `reliability` tier and per-row source provenance.

Blank metric cells stay missing (never zero). Set `reliability` to
VERIFIED_FILING for an official BSE/NSE filing (then source_url is required),
RELIABLE for a reputable third party, or SUPPLEMENTARY for an estimate.

Run:  python -m intel.make_intake_template
"""
import csv
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from intel import fundamentals as fd  # noqa: E402
from intel.scan_universe import _load_universe  # noqa: E402

OUT = os.path.join(ROOT, "data", "manual", "fundamentals_template.csv")
METRIC_KEYS = [k for k in fd.METRICS]
HEADER = ["symbol", "name", "sector_model", "reliability"] + METRIC_KEYS + \
         ["source_name", "source_url", "period", "retrieved_on"]


def main():
    with open(os.path.join(ROOT, "fundamentals.json"), encoding="utf-8") as f:
        primary = set((json.load(f).get("companies") or {}).keys())
    sectors = fd._load_sectors()
    universe = _load_universe()
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    rows = 0
    with open(OUT, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(HEADER)
        for sym, name in universe:
            if sym in primary:
                continue    # already curated; never overridden by the intake
            sector = sectors.get(sym, "")
            row = {"symbol": sym, "name": name, "sector_model": sector, "reliability": ""}
            w.writerow([row.get(h, "") for h in HEADER])
            rows += 1
    print("Wrote %s with %d rows (sector_model pre-filled). Columns: %d"
          % (os.path.relpath(OUT, ROOT), rows, len(HEADER)))
    # which metrics apply per sector, as a filling guide
    print("Applicable metrics per sector model:")
    for s in sorted(set(sectors.values())):
        print("  %-16s %s" % (s, ", ".join(fd.SECTOR_MODELS.get(s, []))))


if __name__ == "__main__":
    main()
