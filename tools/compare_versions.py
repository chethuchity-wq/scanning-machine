"""
Run two versions of the software on the same studies and list every
difference in the reports: scan type, each field, and each line of text.
Use it before deploying, on studies exported from the clinic with
tools/export_studies.py, so the only differences are the ones you expect.

    python tools/compare_versions.py <export folder>                 (old = the clinic's installed commit)
    python tools/compare_versions.py <export folder> --old 2283b90   (old = any commit)
    python tools/compare_versions.py <export folder> --new HEAD      (new = a commit; default: this folder as it is)

The old version is checked out into a temporary folder; nothing in this
repository changes. Both run with this PC's Python and libraries, with a
scratch database and output folder, and the same fixed clinic settings.
Results are printed and saved to <export folder>/comparison.txt.
"""

from __future__ import annotations

import argparse
import contextlib
import difflib
import json
import os
import subprocess
import sys
import tempfile
import time
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLINIC = {"doctor_name": "Dr. Reference Doctor", "doctor_qual": "MBBS. MDRD.", "referring_default": "Self"}


# ---------------------------------------------------------------------------
# Running one version (in its own process, with its code first on sys.path)
# ---------------------------------------------------------------------------

def run_cases(code: Path, cases: list[Path]) -> dict:
    tmp = Path(tempfile.mkdtemp(prefix="scanreport-compare-"))
    os.chdir(tmp)
    sys.path.insert(0, str(code))
    # Neither version may read this PC's config_local.py
    sys.modules["config_local"] = types.ModuleType("config_local")
    import config
    config.DB_PATH = str(tmp / "app.db")
    config.OUTPUT_DIR = str(tmp / "reports")
    config.DOCTOR_NAME = config.DOCTOR_QUAL = config.REFERRING_DEFAULT = ""
    import pydicom
    from docx import Document
    import fill_report
    import pipeline
    fill_report.OUTPUT_DIR = tmp / "filled"

    results = {}
    for case in cases:
        started = time.perf_counter()
        try:
            with open(os.devnull, "w") as quiet, contextlib.redirect_stdout(quiet):
                datasets = [pydicom.dcmread(str(f)) for f in sorted((case / "study").rglob("*.dcm"))]
                measurements = []
                for ds in datasets:
                    measurements += pipeline.process_dataset(ds)
                measurements = pipeline._deduplicate_measurements(measurements)
                patient = pipeline.extract_patient_info(datasets[0])
                image_ds = next((d for d in datasets if str(d.get("Modality", "")).upper() == "US"), datasets[-1])
                path, scan_type, confidence, _ = pipeline.generate_docx_from_dicom(
                    image_ds, measurements, patient, clinic_info=CLINIC)
                data = pipeline._build_docx_data(patient, measurements, clinic_info=CLINIC)
            lines = ([p.text for p in fill_report._iter_paragraphs(Document(str(path))) if p.text.strip()]
                     if path else [])
            results[case.name] = {
                "scan_type": scan_type,
                "confidence": round(confidence, 2),
                "fields": {k: v for k, v in sorted(data.items()) if not k.startswith("_")},
                "unit_warnings": data.get("_unit_warnings", []),
                "report": lines,
                "seconds": round(time.perf_counter() - started, 1),
            }
        except Exception as e:
            results[case.name] = {"error": f"{type(e).__name__}: {e}"}
    return results


# ---------------------------------------------------------------------------
# Comparing
# ---------------------------------------------------------------------------

def checkout(commit: str) -> Path:
    folder = Path(tempfile.mkdtemp(prefix="scanreport-version-")) / "code"
    subprocess.run(["git", "worktree", "add", "--detach", str(folder), commit],
                   cwd=ROOT, check=True, capture_output=True)
    return folder


def remove_checkout(folder: Path) -> None:
    subprocess.run(["git", "worktree", "remove", "--force", str(folder)], cwd=ROOT, capture_output=True)


def run_version(code: Path, cases: list[Path]) -> dict:
    out = Path(tempfile.mkdtemp(prefix="scanreport-result-")) / "result.json"
    subprocess.run([sys.executable, str(Path(__file__).resolve()), "--run", str(code), str(out),
                    *map(str, cases)], check=True)
    return json.loads(out.read_text(encoding="utf-8"))


def compare(old: dict, new: dict) -> list[str]:
    if "error" in old or "error" in new:
        return [f"old: {old.get('error', 'ok')} | new: {new.get('error', 'ok')}"]
    problems = []
    if old["scan_type"] != new["scan_type"]:
        problems.append(f"scan type: {old['scan_type']!r} -> {new['scan_type']!r}")
    for key in sorted(set(old["fields"]) | set(new["fields"])):
        if old["fields"].get(key) != new["fields"].get(key):
            problems.append(f"field {key}: {old['fields'].get(key)!r} -> {new['fields'].get(key)!r}")
    if old["unit_warnings"] != new["unit_warnings"]:
        problems.append(f"left blank: {old['unit_warnings']} -> {new['unit_warnings']}")
    if old["report"] != new["report"]:
        diff = difflib.unified_diff(old["report"], new["report"], "old", "new", lineterm="", n=1)
        problems.append("report text:\n    " + "\n    ".join(diff))
    return problems


def main() -> None:
    if len(sys.argv) > 1 and sys.argv[1] == "--run":
        code, out, cases = Path(sys.argv[2]), Path(sys.argv[3]), [Path(c) for c in sys.argv[4:]]
        out.write_text(json.dumps(run_cases(code, cases), indent=2, ensure_ascii=False), encoding="utf-8")
        return

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("export", type=Path, help="folder made by tools/export_studies.py (unzipped)")
    parser.add_argument("--old", help="commit of the old version (default: the clinic's, from export_info.json)")
    parser.add_argument("--new", help="commit of the new version (default: this folder as it is)")
    args = parser.parse_args()

    info_file = args.export / "export_info.json"
    info = json.loads(info_file.read_text()) if info_file.exists() else {}
    old_commit = args.old or info.get("installed_commit")
    if not old_commit:
        parser.error("no --old given and export_info.json has no installed_commit")
    cases = sorted(p for p in args.export.iterdir() if (p / "study").is_dir())
    if not cases:
        parser.error(f"no case folders (with a study/ folder) in {args.export}")

    checkouts = []
    try:
        old_code = checkout(old_commit)
        checkouts.append(old_code)
        new_code = ROOT
        if args.new:
            new_code = checkout(args.new)
            checkouts.append(new_code)
        print(f"Running old version ({old_commit[:10]}) on {len(cases)} studies...")
        old = run_version(old_code, cases)
        print(f"Running new version ({args.new or 'this folder'})...")
        new = run_version(new_code, cases)
    finally:
        for folder in checkouts:
            remove_checkout(folder)

    lines = [f"Old: {old_commit}   New: {args.new or 'working folder'}   Studies: {len(cases)}",
             f"Clinic PC: Python {info.get('python', '?')}, Tesseract {'yes' if info.get('tesseract') else 'no'}",
             ""]
    changed = 0
    for case in cases:
        o, n = old.get(case.name, {}), new.get(case.name, {})
        problems = compare(o, n)
        timing = f"{o.get('seconds', '?')}s -> {n.get('seconds', '?')}s"
        if problems:
            changed += 1
            lines.append(f"CHANGED  {case.name}  ({timing})")
            lines += [f"  {p}" for p in problems]
        else:
            lines.append(f"same     {case.name}  ({timing})")
    lines += ["", f"{changed} of {len(cases)} reports changed. Check each change is intended before deploying."]
    report = "\n".join(lines)
    print("\n" + report)
    (args.export / "comparison.txt").write_text(report + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
