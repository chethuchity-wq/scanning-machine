"""
Reference cases: a study (or its values) plus the report it must produce,
checked by hand once and then compared on every test run. A change that
alters any field or any line of a report fails the tests until the new
output is checked and recorded again with tools/record_reference.py.

A case is a folder holding either

  study/*.dcm         a real, anonymised study as the scanner sent it, or
  measurements.json   {"scan_type": "...", "patient": {...}, "measurements": [...]}
                      values as they come out of extraction (no DICOM needed)

and, once recorded, expected.json.

Cases live in tests/reference_cases/ (examples, no patient data - committed)
and in the folder named by the SCANREPORT_REFERENCE_DIR environment variable
(real anonymised studies - never committed).
"""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import config

ROOT = Path(__file__).resolve().parent.parent
EXAMPLE_CASES = Path(__file__).resolve().parent / "reference_cases"
EXPECTED_FILE = "expected.json"

# Fixed clinic settings, so reports don't depend on this PC's database
CLINIC = {"doctor_name": "Dr. Reference Doctor", "doctor_qual": "MBBS. MDRD.", "referring_default": "Self"}


def case_dirs() -> list[Path]:
    roots = [EXAMPLE_CASES]
    if os.environ.get("SCANREPORT_REFERENCE_DIR"):
        roots.append(Path(os.environ["SCANREPORT_REFERENCE_DIR"]))
    cases = []
    for root in roots:
        if root.is_dir():
            cases += sorted(p for p in root.iterdir()
                            if (p / "measurements.json").exists() or (p / "study").is_dir())
    return cases


def ocr_available() -> bool:
    cmd = getattr(config, "TESSERACT_CMD", None)
    return bool((cmd and Path(cmd).exists()) or shutil.which("tesseract"))


def _report_lines(path: Path) -> list[str]:
    import fill_report
    from docx import Document
    return [p.text for p in fill_report._iter_paragraphs(Document(str(path))) if p.text.strip()]


def run_case(case: Path) -> dict:
    """Produce the case's result: scan type, report fields and the report's text."""
    import fill_report
    import pipeline

    uses_dicom = not (case / "measurements.json").exists()
    if uses_dicom:
        import pydicom
        datasets = [pydicom.dcmread(str(f)) for f in sorted((case / "study").rglob("*.dcm"))]
        if not datasets:
            raise ValueError(f"{case}: study/ has no .dcm files")
        measurements = []
        for ds in datasets:
            measurements += pipeline.process_dataset(ds)
        measurements = pipeline._deduplicate_measurements(measurements)
        patient = pipeline.extract_patient_info(datasets[0])
        image_ds = next((ds for ds in datasets if str(ds.get("Modality", "")).upper() == "US"), datasets[-1])
        overrides = json.loads((case / "case.json").read_text()) if (case / "case.json").exists() else {}
        path, scan_type, _, _ = pipeline.generate_docx_from_dicom(
            image_ds, measurements, patient, clinic_info=CLINIC, scan_type=overrides.get("scan_type"))
    else:
        spec = json.loads((case / "measurements.json").read_text())
        measurements, patient, scan_type = spec["measurements"], spec.get("patient", {}), spec["scan_type"]
        path = None

    data = pipeline._build_docx_data(patient, measurements, clinic_info=CLINIC)
    if path is None and scan_type != "unknown":
        path = fill_report.generate_report(scan_type, data)

    return {
        "source": "dicom" if uses_dicom else "measurements",
        "ocr": ocr_available() if uses_dicom else None,
        "scan_type": scan_type,
        "fields": {k: v for k, v in sorted(data.items()) if not k.startswith("_")},
        "unit_warnings": data.get("_unit_warnings", []),
        "report": _report_lines(path) if path else [],
    }


def load_expected(case: Path) -> dict | None:
    f = case / EXPECTED_FILE
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else None


def save_expected(case: Path, result: dict) -> None:
    (case / EXPECTED_FILE).write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
