"""
Export a spread of studies from a clinic's Orthanc for testing a new version
on your own PC. Read-only: it changes nothing in Orthanc, the dashboard
database or the reports.

Standalone on purpose - it needs only the libraries the clinic PC already
has (requests, pydicom), so it can be copied to the clinic PC by itself and
run there without updating the installed version first.

Run on the clinic PC, from the installation folder (where config.py is):

    cd C:\\scanning-machine
    .venv\\Scripts\\python.exe export_studies.py --per-type 3

It picks the most recent studies of each report type from the dashboard
database, downloads them from Orthanc, and replaces the patient's name, ID,
birth date and other identifying tags. Then it zips the result for copying
back with AnyDesk's file transfer.

THE EXPORT IS STILL PATIENT DATA. Ultrasound images usually show the patient's
name burned into the image itself, which tag anonymisation cannot remove.
Copy it only with the clinic's permission, keep it on your PC only (never in
git), and delete it when testing is done.
"""

from __future__ import annotations

import argparse
import json
import platform
import re
import shutil
import sqlite3
import subprocess
import sys
from datetime import datetime
from io import BytesIO
from pathlib import Path

import pydicom
import requests

sys.path.insert(0, str(Path.cwd()))
try:
    import config
except ImportError:
    sys.exit("Run this from the installation folder (the one with config.py), e.g. C:\\scanning-machine")

# Tags that identify the patient. Age, sex, dates and the scanner's exam
# settings are kept: the reports depend on them.
IDENTIFYING_TAGS = [
    "PatientName", "PatientID", "PatientBirthDate", "PatientBirthTime", "OtherPatientIDs",
    "OtherPatientIDsSequence", "OtherPatientNames", "PatientBirthName", "PatientMotherBirthName",
    "PatientAddress", "PatientTelephoneNumbers", "MedicalRecordLocator", "AccessionNumber",
    "PatientComments", "AdditionalPatientHistory", "IssuerOfPatientID", "RequestingPhysician",
    "PerformingPhysicianName", "OperatorsName", "NameOfPhysiciansReadingStudy",
]
_TRAILING_AGE = re.compile(r"\s(\d{1,3})\s*$")


def pick_studies(db_path: Path, per_type: int) -> list[tuple[str, str]]:
    """(orthanc study id, report type) - the newest `per_type` studies of each type."""
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    rows = con.execute("""
        SELECT s.orthanc_study_id, COALESCE(NULLIF(r.scan_type, ''), 'unknown'), MAX(r.generated_at)
        FROM studies s JOIN reports r ON r.study_id = s.id
        WHERE s.orthanc_study_id != ''
        GROUP BY s.id
        ORDER BY MAX(r.generated_at) DESC
    """).fetchall()
    con.close()
    picked, counts = [], {}
    for orthanc_id, scan_type, _ in rows:
        if counts.get(scan_type, 0) < per_type:
            counts[scan_type] = counts.get(scan_type, 0) + 1
            picked.append((orthanc_id, scan_type))
    return picked


def anonymise(ds: pydicom.Dataset, pseudonym: str) -> None:
    # The clinic types the age after the name ("ARUN KUMAR 27"); keep that
    # age so the report's age handling is still tested
    name = str(ds.get("PatientName", "")).replace("^", " ")
    age = _TRAILING_AGE.search(name)
    for keyword in IDENTIFYING_TAGS:
        if keyword in ds:
            del ds[keyword]
    ds.PatientName = pseudonym.replace(" ", "^") + (f" {age.group(1)}" if age else "")
    ds.PatientID = pseudonym.replace(" ", "")


def installed_commit() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True,
                              cwd=Path.cwd(), timeout=20).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--per-type", type=int, default=3, help="studies per report type (default 3)")
    parser.add_argument("--out", type=Path, default=Path.home() / "Desktop" / "scan-export",
                        help="output folder (default: Desktop\\scan-export)")
    args = parser.parse_args()

    db_path = Path(getattr(config, "DB_PATH", "data/app.db"))
    if not db_path.exists():
        sys.exit(f"Dashboard database not found at {db_path.resolve()}")
    session = requests.Session()
    session.auth = (config.ORTHANC_USERNAME, config.ORTHANC_PASSWORD)
    base = config.ORTHANC_URL.rstrip("/")

    studies = pick_studies(db_path, args.per_type)
    if not studies:
        sys.exit("No studies with an Orthanc ID in the dashboard database")
    if args.out.exists():
        sys.exit(f"{args.out} already exists - move or delete it first")
    args.out.mkdir(parents=True)

    exported = []
    for n, (study_id, scan_type) in enumerate(studies, start=1):
        pseudonym = f"CASE {n:02d}"
        case = args.out / f"{scan_type}_{n:02d}"
        try:
            instances = session.get(f"{base}/studies/{study_id}/instances", timeout=60)
            instances.raise_for_status()
            (case / "study").mkdir(parents=True)
            i = 0
            for i, instance in enumerate(instances.json(), start=1):
                raw = session.get(f"{base}/instances/{instance['ID']}/file", timeout=120)
                raw.raise_for_status()
                ds = pydicom.dcmread(BytesIO(raw.content))
                anonymise(ds, pseudonym)
                ds.save_as(case / "study" / f"{i:03d}.dcm")
        except (requests.RequestException, OSError, ValueError) as e:
            print(f"  [SKIP] {scan_type} study {study_id[:8]}: {e}")
            shutil.rmtree(case, ignore_errors=True)
            continue
        if i == 0:
            print(f"  [SKIP] {scan_type} study {study_id[:8]}: no longer in Orthanc")
            shutil.rmtree(case, ignore_errors=True)
            continue
        print(f"  {case.name}: {i} instance(s)")
        exported.append({"case": case.name, "clinic_report_type": scan_type})

    (args.out / "export_info.json").write_text(json.dumps({
        "exported_at": datetime.now().isoformat(timespec="seconds"),
        "installed_commit": installed_commit(),
        "python": platform.python_version(),
        "tesseract": bool(getattr(config, "TESSERACT_CMD", None) and Path(config.TESSERACT_CMD).exists())
                     or bool(shutil.which("tesseract")),
        "cases": exported,
    }, indent=2))
    archive = shutil.make_archive(str(args.out), "zip", args.out)
    print(f"\nExported {len(exported)} studies to {args.out}")
    print(f"Copy this file to your PC: {archive}")
    print("It is patient data (names are burned into the images) - delete both from this PC once copied.")


if __name__ == "__main__":
    main()
