"""
Record what a reference case produces, as the output the tests expect from
now on. Only record after checking the output is right - this is what makes
the tests trust it.

    python tools/record_reference.py <case folder> [<case folder> ...]
    python tools/record_reference.py --all          (every case, e.g. after an intended change)

Prints the scan type, fields and report text for checking, then writes the
case's expected.json. See tests/reference.py for what a case is.
"""

from __future__ import annotations

import argparse
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

# Same isolation as the tests: a scratch database and output folder
_TMP = Path(tempfile.mkdtemp(prefix="scanreport-record-"))
import config  # noqa: E402
config.DB_PATH = str(_TMP / "app.db")
config.OUTPUT_DIR = str(_TMP / "reports")

import fill_report  # noqa: E402
import reference  # noqa: E402

fill_report.OUTPUT_DIR = _TMP / "filled"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("cases", nargs="*", type=Path)
    parser.add_argument("--all", action="store_true", help="record every case found")
    args = parser.parse_args()
    cases = reference.case_dirs() if args.all else args.cases
    if not cases:
        parser.error("give one or more case folders, or --all")

    for case in cases:
        result = reference.run_case(case)
        print(f"\n=== {case.name} ===")
        print(f"scan type: {result['scan_type']}   (OCR available: {result['ocr']})")
        for key, value in result["fields"].items():
            print(f"  {key}: {value}")
        for warning in result["unit_warnings"]:
            print(f"  [left blank] {warning}")
        print("--- report ---")
        print("\n".join(result["report"]))
        reference.save_expected(case, result)
        print(f"--- recorded: {case / reference.EXPECTED_FILE}")


if __name__ == "__main__":
    main()
