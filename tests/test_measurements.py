"""
Turning scanner measurements into report fields: name matching, unit
conversion, gestational age, organ sizes, de-duplication and review flags.
A wrong value here prints on a patient's report, so each rule is pinned down.
"""

import pytest

import pipeline


def m(name, value, unit, context="SR", **extra):
    return {"measurement_name": name, "value": value, "unit": unit, "context": context, **extra}


# ---------------------------------------------------------------------------
# Measurement name -> report field
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("name, field", [
    ("BPD", "bpd"),
    ("Biparietal Diameter", "bpd"),
    ("HC", "hc"),
    ("Femur Length", "fl"),
    ("AC", "ac"),
    ("CRL", "crl"),
    ("Nuchal Translucency", "nt"),
    ("Estimated Weight", "efw"),          # Philips SR name
    ("Estimated Fetal Weight", "efw"),
    ("Fetal Heart Rate", "fhr"),
    ("Right Kidney", "right_kidney_size"),
    ("Lt Ovary Volume", "left_ovary_volume"),
    ("Prostate Volume", "prostate_volume"),
    ("Right Uterine Artery", "doppler_right_pi"),
    ("MCA", "doppler_mca_pi"),
])
def test_measurement_names_map_to_their_field(name, field):
    assert pipeline._measurement_to_field(name) == field


@pytest.mark.parametrize("name", [
    "Placental thickness",   # "ac" inside a word must not become AC
    "Free fluid",            # "fl" inside a word must not become FL
    "HC/AC ratio",           # derived values are not the biometry itself
    "FL percentile",
    "AC z-score",
    "Maternal heart rate",   # never the foetal heart rate
    "Something else",
])
def test_names_that_must_not_fill_a_field(name):
    assert pipeline._measurement_to_field(name) is None


# ---------------------------------------------------------------------------
# Units: the template prints its own unit, so the value must be converted
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("value, unit, field, expected", [
    (92, "mm", "bpd", "9.2"),        # SR biometry in mm -> "cms" on the report
    (9.2, "cm", "bpd", "9.2"),
    (2.1, "mm", "nt", "2.1"),
    (0.21, "cm", "nt", "2.1"),
    (1.85, "kg", "efw", "1850"),
    (1850, "g", "efw", "1850"),
    (145, "bpm", "fhr", "145"),
    (145, "{H.B.}/min", "fhr", "145"),
    (12.5, "ml", "prostate_volume", "12.5"),
    (12500, "mm3", "prostate_volume", "12.5"),
    (1.23, "", "doppler_right_pi", "1.23"),   # dimensionless: passed through
])
def test_values_are_converted_into_the_template_unit(value, unit, field, expected):
    assert pipeline._convert_to_field_unit(value, unit, field) == expected


@pytest.mark.parametrize("value, unit, field", [
    (92, "", "bpd"),          # no unit: can't know if mm or cm
    (92, "furlong", "bpd"),   # unknown unit
    (1850, "mm", "efw"),      # length into a weight field
    ("abc", "mm", "bpd"),     # not a number
])
def test_unconvertible_values_are_left_blank(value, unit, field):
    assert pipeline._convert_to_field_unit(value, unit, field) is None


# ---------------------------------------------------------------------------
# Gestational age
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("value, unit, expected", [
    (90, "d", ("12", "6")),
    (12.857, "wk", ("12", "6")),
    (84, "days", ("12", "0")),
    (0, "d", ("0", "0")),
])
def test_gestational_age_splits_into_weeks_and_days(value, unit, expected):
    assert pipeline._ga_weeks_days(value, unit) == expected


@pytest.mark.parametrize("value, unit", [(90, ""), (90, "months"), ("x", "d"), (-3, "d")])
def test_gestational_age_with_unknown_unit_or_bad_value_is_none(value, unit):
    assert pipeline._ga_weeks_days(value, unit) is None


# ---------------------------------------------------------------------------
# Organ sizes and volumes
# ---------------------------------------------------------------------------

def test_composite_sizes_join_length_width_height_in_cm():
    sizes = pipeline._composite_sizes([
        m("Uterus Height", 39.6, "mm"),
        m("Uterus Length", 66.3, "mm"),
        m("Uterus Width", 3.17, "cm"),
        m("Rt. Kidney Length", 10.2, "cm"),
        m("Rt. Kidney Width", 4.5, "cm"),
    ])
    assert sizes == {"uterus_size": "6.63 x 3.17 x 3.96", "right_kidney_size": "10.2 x 4.5"}


@pytest.mark.parametrize("size, expected", [
    ("4.2 x 3.1 x 3.5", "22.8"),   # 4.2 * 3.1 * 3.5 / 2
    ("4 x 3", ""),                  # needs three sizes
    ("a x b x c", ""),
])
def test_prostate_volume_from_size(size, expected):
    assert pipeline.prostate_volume_from_size(size) == expected


# ---------------------------------------------------------------------------
# Building the report data
# ---------------------------------------------------------------------------

def test_build_docx_data_fills_fields_and_lists_unit_problems():
    data = pipeline._build_docx_data(
        {"patient_name": "TEST PATIENT", "study_date": "2026-10-01", "sex": "F"},
        [
            m("BPD", 92, "mm"),
            m("HC", 330, "mm"),
            m("Femur Length", 70, ""),                   # no unit -> left blank
            m("Composite Ultrasound Age", 230, "d"),
            m("EDD from average ultrasound age", "2026-12-20", "date"),
        ],
        clinic_info={"doctor_name": "Dr. Test", "doctor_qual": "MBBS"},
    )
    assert data["bpd"] == "9.2"
    assert data["hc"] == "33"
    assert "fl" not in data
    assert data["aua_weeks"] == "32" and data["aua_days"] == "6"
    assert data["ga_scan_weeks"] == "32"
    assert data["edd_scan"] == "2026-12-20"
    assert data["_doctor_name"] == "Dr. Test"
    assert len(data["_unit_warnings"]) == 1 and "Femur Length" in data["_unit_warnings"][0]


def test_first_value_for_a_field_wins():
    data = pipeline._build_docx_data({}, [m("BPD", 92, "mm"), m("Biparietal Diameter", 80, "mm")])
    assert data["bpd"] == "9.2"


def test_prostate_volume_is_calculated_when_the_scanner_gives_only_sizes():
    data = pipeline._build_docx_data({}, [
        m("Prostate Length", 4.2, "cm"), m("Prostate Width", 3.1, "cm"), m("Prostate Height", 3.5, "cm"),
    ])
    assert data["prostate_size"] == "4.2 x 3.1 x 3.5"
    assert data["prostate_volume"] == "22.8"


def test_referring_doctor_falls_back_to_the_clinic_default():
    data = pipeline._build_docx_data({"referring_physician": ""}, [], clinic_info={"referring_default": "Self"})
    assert data["ref_by"] == "Self"


# ---------------------------------------------------------------------------
# De-duplication: SR beats DICOM tags beats OCR
# ---------------------------------------------------------------------------

def test_dedup_prefers_sr_over_ocr():
    result = pipeline._deduplicate_measurements([
        m("BPD", 91, "mm", context="OCR"),
        m("BPD", 92, "mm", context="SR"),
    ])
    assert [x["value"] for x in result] == [92]


def test_dedup_prefers_the_reading_the_scanner_marked_selected():
    result = pipeline._deduplicate_measurements([
        m("BPD", 91, "mm"),
        m("BPD", 92, "mm", selected=True),
    ])
    assert [x["value"] for x in result] == [92]


def test_dedup_keeps_different_unlabelled_calliper_readings():
    result = pipeline._deduplicate_measurements([
        m("Dist", 9.7, "cm", context="OCR"),
        m("Dist", 4.1, "cm", context="OCR"),
        m("Dist", 9.7, "cm", context="OCR"),
    ])
    assert sorted(x["value"] for x in result) == [4.1, 9.7]


def test_dedup_drops_non_clinical_entries():
    assert pipeline._deduplicate_measurements([m("Pixel Spacing", 0.1, "mm")]) == []


# ---------------------------------------------------------------------------
# Review flags
# ---------------------------------------------------------------------------

def test_a_clean_report_is_not_flagged():
    flagged, reason = pipeline._compute_review_flags("nt_scan", 0.95, 5, 3, True)
    assert not flagged and reason == ""


@pytest.mark.parametrize("args, kwargs, text", [
    (("unknown", 0.0, 5, 3, False), {}, "scan type not identified"),
    (("nt_scan", 0.3, 5, 3, True), {}, "low classification confidence"),
    (("nt_scan", 0.9, 0, 3, True), {}, "no measurements extracted"),
    (("nt_scan", 0.9, 5, 0, True), {}, "no images captured"),
    (("nt_scan", 0.9, 5, 3, False), {}, "Word report generation failed"),
    (("nt_scan", 0.9, 5, 3, True), {"dropped_measurements": 2}, "2 measurement(s) left blank"),
    (("nt_scan", 0.9, 5, 3, True), {"doctor_name_missing": True}, "doctor name not set"),
])
def test_questionable_reports_are_flagged(args, kwargs, text):
    flagged, reason = pipeline._compute_review_flags(*args, **kwargs)
    assert flagged and text in reason


# ---------------------------------------------------------------------------
# Patient name and age
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("raw, expected", [
    ("ARUN KUMAR 27", ("ARUN KUMAR", "27")),
    ("ARUN KUMAR", ("ARUN KUMAR", "")),
    ("BABY 0", ("BABY 0", "")),        # 0 is not an age
    ("ROOM 404", ("ROOM 404", "")),    # over 120 is not an age
])
def test_age_typed_after_the_name_is_split_off(raw, expected):
    assert pipeline.split_name_age(raw) == expected
