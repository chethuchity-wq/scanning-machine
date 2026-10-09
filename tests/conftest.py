"""
Test setup: every test run uses its own temporary database and output folders,
so tests never touch the clinic's data/app.db or reports/.

The paths are set here, before any project module is imported, because
webapp.db and pipeline read them at import time.
"""

import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

_TMP = Path(tempfile.mkdtemp(prefix="scanreport-tests-"))

import config  # noqa: E402

config.DB_PATH = str(_TMP / "app.db")
config.OUTPUT_DIR = str(_TMP / "reports")
config.MEASUREMENTS_DIR = str(_TMP / "measurements")
config.DICOM_CACHE_DIR = str(_TMP / "dicom_cache")
config.WATCH_STATE_FILE = str(_TMP / "watch_state.json")
config.SESSION_SECRET_FILE = str(_TMP / "session_secret.txt")
config.HEARTBEAT_URL = ""
# Tests must not depend on what this PC's config_local.py says
config.DOCTOR_NAME = ""
config.DOCTOR_QUAL = ""
config.REFERRING_DEFAULT = ""


@pytest.fixture(autouse=True)
def _reports_to_tmp(tmp_path, monkeypatch):
    """Word reports from each test go to that test's own folder."""
    import fill_report
    monkeypatch.setattr(fill_report, "OUTPUT_DIR", tmp_path / "filled")
