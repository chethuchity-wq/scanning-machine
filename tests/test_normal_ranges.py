"""
Normal ranges used to mark values ABOVE / BELOW normal on the
measurements-only PDF.
"""

import pytest

from normal_ranges import evaluate_measurement, find_normal_range


@pytest.mark.parametrize("name, unit, label", [
    ("Liver Span", "cm", "Liver Span"),
    ("liver span", "cm", "Liver Span"),
    ("Liver", "cm", "Liver Span"),
    ("Right Kidney Length", "cm", "Right Kidney"),
    ("CBD", "mm", "CBD"),
    ("RI", "", "RI"),
    ("Spleen", "cm", "Spleen"),
])
def test_names_find_their_range(name, unit, label):
    nr = find_normal_range(name, unit)
    assert nr is not None and nr.measurement == label


@pytest.mark.parametrize("name, unit", [
    ("Uterine Artery PI", ""),    # "ute-ri-ne" must not match renal RI
    ("Umbilical Artery RI", ""),  # an obstetric RI is not a renal RI
    ("Placenta Thickness", "cm"), # "p-la-centa" must not match left atrium
    ("Lateral Ventricle", "cm"),
    ("Femur Length", "mm"),
    ("Dist", "cm"),
])
def test_unrelated_names_find_no_range(name, unit):
    assert find_normal_range(name, unit) is None


def test_unit_must_match():
    assert find_normal_range("CBD", "cm") is None


@pytest.mark.parametrize("name, value, unit, status", [
    ("Spleen", 11.0, "cm", "normal"),
    ("Spleen", 13.5, "cm", "high"),
    ("Right Kidney", 8.0, "cm", "low"),
    ("Right Kidney", 10.5, "cm", "normal"),
    ("Uterine Artery PI", 1.2, "", "unknown"),
])
def test_evaluate_measurement(name, value, unit, status):
    assert evaluate_measurement(name, value, unit)["status"] == status
