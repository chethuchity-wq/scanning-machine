"""
Every reference case must still produce exactly the report recorded for it.
See tests/reference.py for what a case is and how to add one.
"""

import difflib

import pytest

import reference

CASES = reference.case_dirs()


@pytest.mark.parametrize("case", CASES, ids=[c.name for c in CASES])
def test_reference_case(case):
    expected = reference.load_expected(case)
    if expected is None:
        pytest.skip(f"{case.name}: not recorded yet - check its output, then run "
                    f"python tools/record_reference.py \"{case}\"")
    result = reference.run_case(case)
    if expected.get("ocr") is not None and expected["ocr"] != result["ocr"]:
        pytest.skip(f"{case.name}: recorded {'with' if expected['ocr'] else 'without'} Tesseract OCR; "
                    f"this PC is the other way round")

    problems = []
    if result["scan_type"] != expected["scan_type"]:
        problems.append(f"scan type: expected {expected['scan_type']!r}, got {result['scan_type']!r}")
    for key in sorted(set(expected["fields"]) | set(result["fields"])):
        want, got = expected["fields"].get(key), result["fields"].get(key)
        if want != got:
            problems.append(f"field {key}: expected {want!r}, got {got!r}")
    if result["unit_warnings"] != expected["unit_warnings"]:
        problems.append(f"unit warnings: expected {expected['unit_warnings']}, got {result['unit_warnings']}")
    if result["report"] != expected["report"]:
        diff = difflib.unified_diff(expected["report"], result["report"], "expected", "now", lineterm="", n=1)
        problems.append("report text changed:\n" + "\n".join(diff))
    assert not problems, f"{case.name}:\n" + "\n".join(problems)
