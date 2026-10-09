"""
Word reports: every form fills, the PCPNDT declaration names the right
doctor (or a blank line, never someone else), and missing values print as
fill-in lines the doctor can't miss.
"""

import pytest
from docx import Document

import fill_report

SCAN_TYPES = list(fill_report.SCAN_GENERATORS)


def report_text(path) -> str:
    return "\n".join(p.text for p in fill_report._iter_paragraphs(Document(str(path))))


def base_data(**extra):
    return {"patient_name": "TEST PATIENT", "age": "30", "date": "2026-10-01", "_sex": "F", **extra}


@pytest.mark.parametrize("scan_type", SCAN_TYPES)
def test_every_form_fills_without_leftover_placeholders(scan_type):
    path = fill_report.generate_report(scan_type, base_data(_doctor_name="Dr. Test Name", _doctor_qual="MBBS"))
    text = report_text(path)
    assert path.exists() and path.suffix == ".docx"
    assert "{{" not in text and "}}" not in text
    assert "TEST PATIENT" in text
    assert "01/10/2026" in text    # dates print DD/MM/YYYY


@pytest.mark.parametrize("scan_type", ["early_pregnancy", "nt_scan", "anomaly_scan", "growth_scan"])
def test_obstetric_declaration_names_the_clinic_doctor(scan_type):
    text = report_text(fill_report.generate_report(scan_type, base_data(_doctor_name="Dr. Test Name")))
    assert "Dr. Test Name" in text
    assert "neither detected nor disclosed the sex" in text


@pytest.mark.parametrize("scan_type", ["early_pregnancy", "nt_scan", "anomaly_scan", "growth_scan"])
def test_declaration_without_a_doctor_prints_a_blank_line(scan_type):
    text = report_text(fill_report.generate_report(scan_type, base_data()))
    assert fill_report.DOCTOR_BLANK in text


def test_values_print_and_missing_values_print_a_fill_in_line():
    text = report_text(fill_report.generate_report("growth_scan", base_data(bpd="9.2")))
    assert "9.2" in text
    assert fill_report.MISSING_VALUE in text


def test_reports_are_never_overwritten():
    first = fill_report.generate_report("nt_scan", base_data())
    second = fill_report.generate_report("nt_scan", base_data())
    assert first != second and first.exists() and second.exists()
    assert second.stem.endswith("_2")


def test_report_is_filed_under_the_scan_date():
    path = fill_report.generate_report("nt_scan", base_data(date="2026-09-20"))
    assert "20260920" in path.name


def test_unknown_scan_type_is_refused():
    with pytest.raises(ValueError):
        fill_report.generate_report("chest_xray", base_data())


@pytest.mark.parametrize("value, expected", [
    ("2026-10-01", "01/10/2026"),
    ("20261001", "01/10/2026"),
    ("01/10/2026", "01/10/2026"),
    ("not a date", "not a date"),
])
def test_display_date(value, expected):
    assert fill_report._display_date(value) == expected
