"""Run all 15 sample invoices and print PASS/FAIL against the expected result.

    python scripts/run_evals.py            # offline parser (no key needed)
    python scripts/run_evals.py --mode groq
Uses a separate throwaway database so your demo data is not touched.
"""
import argparse
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
ap = argparse.ArgumentParser()
ap.add_argument("--mode", default="offline", choices=["offline", "auto", "groq"])
args = ap.parse_args()
os.environ["INVOICE_DESK_DB"] = str(Path(tempfile.mkdtemp()) / "evals.db")

from invoicedesk import evals  # noqa: E402

rows = evals.run_all(reset=True, mode=args.mode)
bad = 0
for r in rows:
    flag = "PASS" if r["pass"] else "FAIL"
    bad += not r["pass"]
    print(f"{flag}  {r['file']:<42} expected {r['expected']:<9} got {r['got']:<9} primary {r['got_primary']}")
    if not r["pass"]:
        print(f"      expected primary {r['expected_primary']}; findings: {r['types']}")
print(f"\n{len(rows) - bad}/{len(rows)} passed")
sys.exit(1 if bad else 0)
