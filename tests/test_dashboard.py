"""
Dashboard: pages load, scans are scoped to their clinic, and the worklist
shows what the pipeline recorded.
"""

import pytest
from fastapi.testclient import TestClient

import config
from webapp import db


@pytest.fixture(scope="module")
def client():
    config.DASHBOARD_LOGIN_REQUIRED = False
    from webapp import main
    main.LOGIN_REQUIRED = False
    # With logins off the dashboard only answers the PC itself
    return TestClient(main.app, client=("127.0.0.1", 50000))


@pytest.fixture(scope="module")
def study_id():
    clinic = db.get_default_clinic_id()
    db.record_report(
        clinic_id=clinic, patient_name="TEST^PATIENT", patient_id="P1", study_date="2026-10-01",
        report_type="docx", scan_type="nt_scan", file_path="missing.docx", orthanc_study_id="abc-123",
        needs_review=True, review_reason="no images captured",
    )
    return db.list_day_studies(clinic, "2026-10-01")[0]["study_id"]


def test_worklist_shows_the_recorded_scan(client, study_id):
    r = client.get("/?day=2026-10-01")
    assert r.status_code == 200
    assert "TEST PATIENT" in r.text


def test_pages_load(client, study_id):
    for path in ["/", f"/study/{study_id}", "/search?q=TEST", "/settings", "/day-status?day=2026-10-01"]:
        assert client.get(path).status_code == 200, path


def test_unknown_scan_is_404(client):
    assert client.get("/study/999999").status_code == 404
    assert client.get("/study/999999/scan/image_01.jpg").status_code == 404


def test_scan_image_names_are_restricted(client, study_id):
    assert client.get(f"/study/{study_id}/scan/..%5Capp.db").status_code == 404


def test_other_networks_are_refused_without_logins(study_id):
    from webapp import main
    outsider = TestClient(main.app, client=("192.168.1.50", 50000))
    assert outsider.get("/").status_code == 403


def test_day_signature_changes_when_a_report_is_added(study_id):
    clinic = db.get_default_clinic_id()
    before = db.day_signature(clinic, "2026-10-01")
    db.record_report(
        clinic_id=clinic, patient_name="TEST^PATIENT", patient_id="P1", study_date="2026-10-01",
        report_type="docx", scan_type="nt_scan", file_path="missing_2.docx", orthanc_study_id="abc-123",
    )
    assert db.day_signature(clinic, "2026-10-01") != before
    # Same Orthanc study: still one scan on the list
    assert len(db.list_day_studies(clinic, "2026-10-01")) == 1


def test_study_lookup_is_scoped_to_the_clinic(study_id):
    clinic = db.get_default_clinic_id()
    assert db.study_orthanc_id(clinic, study_id) == "abc-123"
    assert db.study_orthanc_id(clinic + 1, study_id) is None
    assert db.get_study(clinic + 1, study_id) is None


def test_health_reports_the_last_report_without_patient_details(client, study_id):
    r = client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok" and body["database"] is True and body["last_report_at"]
    assert "TEST" not in r.text


def test_indexes_exist():
    from sqlalchemy import text
    with db.engine.connect() as conn:
        names = {row[0] for row in conn.execute(text("SELECT name FROM sqlite_master WHERE type='index'"))}
    assert {"ix_studies_clinic_date", "ix_studies_orthanc", "ix_reports_study"} <= names
