# Engineering plan

How to take this software from a working clinic tool to a product built to
industry standards. It covers the development process, testing, architecture,
security, releases, speed, and the order to do the work in.

Related documents:

- `PACKAGING.md`: compiled installer, licensing and signed updates
- `DEPLOY.md`: installing at a clinic today

---

## Decisions already made

### Rebuild in this repository, not a new one

The code is about 7,500 lines of Python plus the web app. The valuable parts are
not its structure but what it has learned:

- the clinical logic (`normal_ranges.py`, `measurement_rules.py`, gestational
  age and EFW calculations)
- the fixes for how each ultrasound machine lays out its screen
  (`ocr_extract.py`, `scan_classifier.py`)
- the report layouts in `fill_report.py` (PCPNDT declaration, print sizes,
  letterhead spacing)
- the git history, which explains why things are the way they are

A rewrite would bring back bugs that are already fixed. With medical reports,
that risk is the main reason not to rewrite. The code is restructured in place,
in small steps, with tests guarding each step.

### Stay with Python

| Language | Used in medical imaging for | Fit here |
|---|---|---|
| C++ | Software on the scanners themselves, high-performance viewers, Orthanc | Overkill; slow to develop |
| C# / .NET | Windows clinic software, RIS and PACS systems, reporting tools | The only serious alternative; consider it only for a native desktop app or if a buyer requires it |
| Java | Large hospital PACS systems (dcm4che) | Suited to large hospital server systems |
| **Python** | Imaging AI, DICOM processing, more and more production pipelines | **Best fit** |
| TypeScript | Web front ends, browser image viewers (OHIF) | Possibly later, for the dashboard |

Reasons:

- pydicom, Tesseract, python-docx, FastAPI and NumPy cover everything the
  software does, and Python is the strongest choice if AI is added later.
- Speed problems come from waiting and from external programs (Orthanc, OCR,
  Word), not from Python. A C++ version calling the same programs would be
  just as slow. See [Speed](#speed).
- A Nuitka-compiled `.exe` is harder to reverse than C# or Java, which decompile
  to readable source without a paid obfuscator.

Python is made strict with type hints checked by `mypy`, the `ruff` linter,
`pytest`, and pinned dependency versions.

---

## 1. Development process

The software reads patient scans, writes diagnostic reports and prints a
statutory PCPNDT declaration. It is built as medical software first.

- **IEC 62304** (software lifecycle for medical-device software): written
  requirements, a design, each requirement traced to a test, and release
  records. Keeping these from now on makes later certification cheap.
- **ISO 14971** (risk management): a risk file of what could go wrong and how
  the software prevents or flags each. Starting list:
  - measurement attached to the wrong patient
  - OCR misreads a value
  - normal range applied at the wrong gestational age
  - wrong report form chosen (scan type misclassified)
  - doctor name missing or wrong in the PCPNDT declaration
  - report silently not generated (pipeline stopped)
- **ISO 13485** (quality-management system): needed for CDSCO approval or
  selling abroad.
- **Git workflow:** protected `master`, changes merged through reviewed pull
  requests, CI (automatic build and tests) on every change.

## 2. Testing

There are no automated tests for the project's own code today. This is the
first gap to close.

1. **Reference studies:** anonymised real studies from each supported
   ultrasound machine model, each with its correct report checked by hand.
   Every build regenerates all of them and compares field by field. This is
   the most valuable test.
2. **Unit tests** for `measurement_rules.py`, `normal_ranges.py` and the
   gestational age and EFW calculations, checked against published reference
   tables.
3. **OCR accuracy:** the share of fields read correctly, per machine model. A
   release cannot ship if accuracy drops.
4. **End-to-end test:** push DICOM to a test Orthanc and check that the report
   appears in the worklist.
5. **Install and upgrade tests** on a clean Windows virtual machine.

## 3. Architecture

```
Orthanc ─► Ingest ─► Extract ─► Rules ─► Draft report ─► Doctor review ─► Final (signed, locked)
           (queue)   SR first,  versioned               (worklist)        audit trail
                     OCR next,  normal-range
                     with       tables
                     confidence
```

- **Durable job queue** with retries; processing the same study twice never
  creates a duplicate report. Replaces `watch_state.json`.
- **Extraction ranked by reliability:** DICOM SR first, then DICOM tags, then
  OCR. Every value carries its source and a confidence score; low-confidence
  values are highlighted for review.
- **Rules and normal ranges as versioned data** with cited references, not
  Python code. Each report records which rules version produced it.
- **The doctor stays in control:** the software only produces drafts. A report
  is final only when a logged-in doctor approves it. It is then locked; any
  change creates a new version.
- **Clear module boundaries** with defined inputs and outputs, each testable on
  its own.
- **Database:** SQLite with WAL mode and Alembic migrations for a single
  clinic; PostgreSQL if hosted or multi-clinic.

Target package layout:

```
src/scanreport/
    ingest/      orthanc_client, read_dicom, job queue
    extract/     SR, tags, ocr_extract, image_extract → values with source + confidence
    classify/    scan_classifier
    rules/       measurement_rules, normal_ranges (→ versioned data files)
    render/      fill_report, report_generator, docx_pdf
    web/         webapp/*
    core/        config (ProgramData paths), licensing, logging, audit
tests/
tools/
```

`pipeline.py` (about 1,050 lines) and `fill_report.py` (about 1,160 lines) carry
most of the risk and are split most carefully.

## 4. Security and privacy

Governed by the DPDP Act and PCPNDT record-keeping.

- Individual logins with roles: doctor, operator, admin. No shared accounts.
- **Audit log** of who viewed, edited, approved or printed each report. It can
  only be added to, never edited.
- Database and backups encrypted at rest; HTTPS for the dashboard, even on the
  local network.
- Automatic, tested backups, kept for the retention period PCPNDT requires
  (confirm the exact period).
- `pip-audit` dependency scanning, an SBOM (list of every library shipped), and
  pinned versions instead of `>=` in `requirements.txt`.

## 5. Release and operations

- Semantic version numbers (for example 1.4.0) and a changelog.
- Signed builds and update packages (see `PACKAGING.md`), plus an Authenticode
  code-signing certificate so Windows does not warn about an unknown publisher.
- Structured logs, a health page, and an optional heartbeat to your server
  ("clinic X: last report 2 hours ago"), so a stopped pipeline is noticed before
  the clinic notices.
- Remote-support procedure, incident log, and a way to warn clinics about a bad
  release.

## 6. Interoperability

- A **DICOM Conformance Statement** stating which DICOM features and data types
  are accepted.
- Later: HL7 or FHIR export for hospitals, and DICOM SR or encapsulated-PDF
  output back to the PACS.

---

## Speed

Two speeds matter: how long a report takes to appear after a scan, and how
fast the dashboard responds.

### Measure first

Timing logs are in place:

- **Pipeline**, per study:
  - `[TIME] Orthanc marked it complete Ns after the last image`: Orthanc's wait
    before the pipeline starts.
  - `[TIME] total … | Orthanc lookups … | read N instance(s) … (download …,
    values/OCR …, images …) | save images … | report … | record …`.
    Download, OCR and image times are summed over the parallel workers.
- **Dashboard:** any request taking 0.5 s or more prints
  `[dashboard] [TIME] GET <path> took Ns`.

Collect a normal clinic day of these lines before changing anything else.

### Already fixed

- Database indexes on scan date, Orthanc ID and each scan's reports.
- Worklist and search load all reports in one query instead of one per scan.
- Each scan image on the study page does one small lookup instead of
  re-loading the whole day's list.

### Likely causes, to confirm with the logs

| Where | Cause | Fix |
|---|---|---|
| Orthanc `StableAge` | Default 60 s wait after the last image before the study counts as complete | Set to 10–15 s in `orthanc.json`, or start processing as images arrive |
| Poll interval (`config.py`) | Up to 10 s more | 2–3 s |
| OCR | A new `tesseract.exe` per call, several calls per image | Skip OCR when SR or tags give the values; crop and shrink before OCR; keep Tesseract loaded (`tesserocr`) |
| Word → PDF on first print | Word starts from scratch for every PDF | Keep one Word instance running |
| Study page | Report images embedded in the page as base64; the day's list loaded three times per view | Serve images as separate files; load the day's list once |

---

## Running the checks

```
python -m pip install -r requirements-dev.txt
python -m ruff check .          # lint
python -m pytest                # all tests
python -m pip_audit -r requirements.txt   # known security problems in libraries
```

GitHub runs lint and tests on every push, on Windows with Python 3.11 and
3.12 (`.github/workflows/tests.yml`).

Dependencies are pinned to exact versions in `requirements.txt`. To upgrade a
library: change its version, run the tests, then deploy. Check that the new
version still supports Python 3.11, which clinic PCs may run.

### Reference cases

A reference case is a study, or its extracted values, plus the report it must
produce, checked by hand once. Every test run regenerates the report and
fails on any change to the scan type, a field or a line of text.

- **Example cases** in `tests/reference_cases/` use scanner-style values with
  no patient data. They are committed.
- **Real cases** are anonymised studies kept in a folder outside the
  repository. Set `SCANREPORT_REFERENCE_DIR` to that folder. Never commit them.

To add a real case:

1. Make a folder `<case name>/study/` in the reference folder and put the
   study's anonymised `.dcm` files in it. Optionally add `case.json` with
   `{"scan_type": "..."}` to force the report form.
2. Run `python tools/record_reference.py "<case folder>"`. It prints the scan
   type, fields and report text.
3. Check that output against the scan. If it is right, keep the
   `expected.json` it wrote. If not, fix the code first and record again.

Cases recorded with Tesseract are skipped on a PC without it, and the other
way round, because OCR changes which values are found.

After an intended change to reports, check the differences the tests show,
then run `python tools/record_reference.py --all`.

---

## Order of work

1. **Measure speed** with the timing logs and fix the biggest delays.
2. **Reference-study tests** capturing today's report output. Nothing is
   restructured before these exist. *The harness, unit tests and three example
   cases are in place; real anonymised studies from each scanner model still
   need adding.*
3. **Doctor approval and audit log.**
4. **Rules and normal ranges as versioned data.**
5. **Restructure into the package layout**, one module at a time, on a branch,
   each step passing the reference tests.
6. **Packaging, licensing and signed updates** (`PACKAGING.md`).
7. **Requirements and risk documents** written alongside every step, ready for
   CDSCO approval when needed.
