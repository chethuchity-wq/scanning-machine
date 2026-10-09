"""
The export and comparison tools used before deploying a new version.
"""

import sqlite3
import sys
from pathlib import Path

import pydicom
from pydicom.dataset import Dataset

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import compare_versions  # noqa: E402
import export_studies  # noqa: E402


def test_anonymise_removes_identity_and_keeps_report_inputs():
    ds = Dataset()
    ds.PatientName = "LATHA^K 27"
    ds.PatientID = "KOL-0042"
    ds.PatientBirthDate = "19990101"
    ds.AccessionNumber = "A1"
    ds.PatientSex = "F"
    ds.PatientAge = "027Y"
    ds.StudyDate = "20261001"
    ds.ReferringPhysicianName = "Dr^Ref"
    export_studies.anonymise(ds, "CASE 03")
    assert "LATHA" not in str(ds.PatientName) and "KOL-0042" not in ds.PatientID
    assert str(ds.PatientName) == "CASE^03 27"     # typed-in age kept
    assert ds.PatientID == "CASE03"
    assert "PatientBirthDate" not in ds and "AccessionNumber" not in ds
    assert ds.PatientSex == "F" and ds.PatientAge == "027Y" and ds.StudyDate == "20261001"


def test_pick_studies_takes_the_newest_of_each_type(tmp_path):
    db = tmp_path / "app.db"
    con = sqlite3.connect(db)
    con.executescript("""
        CREATE TABLE studies (id INTEGER PRIMARY KEY, orthanc_study_id TEXT);
        CREATE TABLE reports (id INTEGER PRIMARY KEY, study_id INTEGER, scan_type TEXT, generated_at TEXT);
        INSERT INTO studies VALUES (1, 'nt-old'), (2, 'nt-new'), (3, 'abd'), (4, ''), (5, 'unk');
        INSERT INTO reports VALUES
            (1, 1, 'nt_scan', '2026-09-01'), (2, 2, 'nt_scan', '2026-10-01'),
            (3, 3, 'abdomen_pelvis_male', '2026-09-15'), (4, 4, 'nt_scan', '2026-10-05'),
            (5, 5, '', '2026-09-20');
    """)
    con.commit()
    con.close()
    assert export_studies.pick_studies(db, per_type=1) == [
        ("nt-new", "nt_scan"), ("unk", "unknown"), ("abd", "abdomen_pelvis_male"),
    ]


def result(**changes):
    base = {"scan_type": "nt_scan", "fields": {"crl": "6.1", "nt": "1.6"}, "unit_warnings": [],
            "report": ["CRL 6.1 cm", "NT 1.6 mm"]}
    return {**base, **changes}


def test_compare_finds_no_change_in_identical_reports():
    assert compare_versions.compare(result(), result()) == []


def test_compare_lists_each_change():
    problems = compare_versions.compare(
        result(),
        result(scan_type="early_pregnancy", fields={"crl": "6.12", "nt": "1.6"}, report=["CRL 6.12 cm", "NT 1.6 mm"]),
    )
    text = "\n".join(problems)
    assert "scan type: 'nt_scan' -> 'early_pregnancy'" in text
    assert "field crl: '6.1' -> '6.12'" in text
    assert "-CRL 6.1 cm" in text and "+CRL 6.12 cm" in text
    assert "field nt" not in text


def test_compare_reports_a_crash_in_either_version():
    assert "new: ValueError" in compare_versions.compare(result(), {"error": "ValueError: bad"})[0]


def test_exported_files_are_still_readable_dicom(tmp_path):
    # A real DICOM file shipped with pydicom, read and saved as the export does
    from pydicom import examples
    ds = pydicom.dcmread(examples.get_path("ct"))
    pixels = ds.pixel_array.copy()
    export_studies.anonymise(ds, "CASE 01")
    path = tmp_path / "001.dcm"
    ds.save_as(path)
    saved = pydicom.dcmread(path)
    assert str(saved.PatientName) == "CASE^01" and saved.PatientID == "CASE01"
    assert (saved.pixel_array == pixels).all()   # images untouched
