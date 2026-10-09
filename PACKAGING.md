# Packaging the software for sale

How to sell this software to clinics without giving them the source code. It
covers what to build, how it is split into two parts, and the order to build it
in.

Today a clinic PC installs the app by cloning the GitHub repository (see
`DEPLOY.md`). That gives every customer the full source. This document replaces
that with a compiled installer, a license check, and signed update packages.

---

## The idea in one paragraph

You ship the software in **two parts**:

1. **The base installer** sets up a clinic PC once.
2. **The app package** is the compiled program, sent again for every new version.

The app and the clinic's data live in separate folders. Installing or updating
the app never touches the clinic's reports, settings, database or license.

---

## Part 1: Base installer (`ScanReport-Setup.exe`)

Run once per clinic. It rarely changes. It:

- Installs or checks for **Tesseract** (OCR) and **Orthanc**. It skips Orthanc
  if the clinic already has a copy.
- Installs the Microsoft Visual C++ runtime that the compiled `.exe` files need.
- Creates the folder layout (see [Folder layout](#folder-layout)).
- Registers two Windows services, **ScanReport Pipeline** and **ScanReport
  Dashboard**, set to start automatically and to restart after a crash or power
  cut.
- Opens the firewall ports: **4242** for DICOM from the ultrasound machine and
  **8000** for the dashboard.
- Starts **license activation**: it shows the machine ID, you send back a license
  file, and it is saved.
- Installs the first version of the app (Part 2) at the end.

Built with **Inno Setup** (free).

## Part 2: App package (`ScanReport-App-<version>.pkg`)

Contains only your program:

- `pipeline.exe`: the watcher that pulls scans from Orthanc and writes reports
- `dashboard.exe`: the web app (worklist, settings, report editor)
- The default report templates, plus the web app's `templates/` and `static/`
  folders
- `version.txt`
- Database migration steps for the new version

The package is a zip **signed with your private key**. The updater refuses any
package whose signature does not check, so nobody can install a modified
version.

---

## Folder layout

```
C:\Program Files\ScanReport\        APP: replaced completely on each update
    app\pipeline.exe
    app\dashboard.exe
    app\templates\                  your default report templates
    app\webapp\templates\, static\
    updater.exe

C:\ProgramData\ScanReport\          CLINIC DATA: never overwritten
    config.ini                      Orthanc URL, ports, paths
    license.lic
    data\app.db                     worklist, settings, doctor name
    reports\
    reports\filled\
    templates\                      clinic's customised templates (used first if present)
    backups\
    logs\
```

Today `config_local.py`, `data/`, `reports/`, `templates/`, `dicom_cache/` and
`watch_state.json` sit inside the code folder. Moving them to `ProgramData` is
the main code change the two-part split needs.

---

## Protecting the code

| Method | How safe | Use it for |
|---|---|---|
| **Nuitka** | Good. It compiles Python to C, so there is no bytecode to decompile. | Building `pipeline.exe` and `dashboard.exe` |
| **Cython** | Good | An extra layer on the most valuable modules: `measurement_rules.py`, `extract_measurements.py`, `scan_classifier.py`, `normal_ranges.py` |
| PyInstaller alone | Weak. Tools like `pyinstxtractor` recover readable source. | Not recommended |
| Docker image | None. The `.py` files are inside the image. | Do not ship to customers |

Also:

- Make the GitHub repository private.
- Remove `git clone` from the clinic install steps.
- Never put the private signing key, `.py` files or `config_local.py` in a
  package.

---

## Licensing

Compiling stops people reading the code. Licensing stops one copy being run on
many machines.

1. On first run, the app works out a **machine ID**: a hash of hardware
   identifiers such as the motherboard and disk serial numbers.
2. The clinic sends you the machine ID.
3. On your PC, a signing tool creates `license.lic` holding
   `{clinic name, machine ID, expiry date, features, max app version}`, signed
   with your **Ed25519 private key**. This tool and the key never leave your PC.
4. The app has only the **public key** built in. At startup, and again from time
   to time while running, it checks the signature, the machine ID and the expiry.
5. If the license is invalid or expired, the dashboard shows "License invalid"
   and the pipeline stops generating reports. Existing reports stay readable.

No internet connection is needed at the clinic. Put the license check in more
than one place in the code, not behind a single `if`, and compile those modules.

The expiry date lets you sell a **yearly subscription or AMC** (annual
maintenance contract) instead of a one-time sale.

---

## How an update is applied

Command: `updater.exe ScanReport-App-1.4.0.pkg`, or double-click the `.pkg`
file.

1. Check the package signature.
2. Check that the license allows this version.
3. Stop both services.
4. Back up `app\` and `data\app.db` into `ProgramData\ScanReport\backups\`.
5. Replace `app\` with the new files.
6. Run the database migrations.
7. Start both services and check that the dashboard responds on port 8000.
8. If any step fails, **roll back automatically** from the backup and restart the
   old version.

Ways to deliver an update:

- **Now:** send the `.pkg` file and apply it over AnyDesk or from a USB stick.
- **Later:** add a "Check for updates" button on the Settings page that downloads
  from your server, only for clinics with a valid license.

---

## What a new clinic receives

1. `ScanReport-Setup.exe`, which already includes the current app package
2. `license.lic`, sent after they give you their machine ID
3. A one-page installation guide (a short replacement for `DEPLOY.md`)

After that, you only send small signed update packages.

---

## Build order

Each step builds on the one before.

### Step 1: Separate the app from the clinic's data
- Move config, database, reports, templates, cache and watch state to
  `C:\ProgramData\ScanReport\`.
- Replace `config_local.py` with `config.ini`.
- Template lookup: try the clinic's `ProgramData` templates first, then the
  defaults in `app\templates\`.
- Keep a development mode that uses the repository folders, so local work is
  unchanged.

### Step 2: Licensing
- Machine ID function.
- License check module with the public key built in.
- `tools/make_license.py` signing tool. Keep the private key outside the
  repository.
- Show the license status on the dashboard's Settings page.

### Step 3: Compile with Nuitka
- `build.bat` produces `pipeline.exe` and `dashboard.exe` in standalone mode.
- Test on a clean Windows PC with no Python installed.

### Step 4: Updater and package signing
- `tools/make_package.py` zips the build, adds `version.txt` and signs it.
- `updater.exe` checks the signature, backs up, replaces, migrates, restarts and
  rolls back on failure.
- Database migrations are numbered steps stored with each version.

### Step 5: Base installer
- An Inno Setup script installs or checks Tesseract and Orthanc, creates the
  folders, registers the services, opens the firewall ports, runs license
  activation and installs the app package.

### Step 6: Paperwork
- An EULA that forbids copying and reverse engineering, shown in the installer.
- A sale or AMC agreement that says who is responsible for report contents.
- Copyright registration in India (optional, but helps if you have to enforce
  your rights).
- Ask a regulatory consultant whether the software counts as Software as a
  Medical Device under the CDSCO (Central Drugs Standard Control Organisation)
  rules, and check the PCPNDT obligations before selling widely.

---

## Limits

No method makes compiled software impossible to reverse engineer. Nuitka plus
licensing makes it hard enough that copying is not worth the effort for a
clinic. The EULA and the contract are what protect you legally.
