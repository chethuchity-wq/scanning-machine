"""
Suggestions for unlabelled calliper values ("Dist 9.70 cm") in the
abdomen-pelvis forms, following the routine scan order.
"""

from measurement_rules import suggest


def image(file, *values, preset="ABD"):
    return {"file": file, "preset": preset,
            "values": [{"value": v, "unit": u} for v, u in values]}


def by_field(suggestions):
    return {s["field"]: s["value"] for s in suggestions}


def test_routine_female_abdomen_pelvis_order():
    images = [
        image("image_01.jpg", ("14.2", "cm")),                               # liver
        image("image_02.jpg", ("10.1", "cm"), ("4.6", "cm")),                # right kidney
        image("image_03.jpg", ("10.4", "cm"), ("4.9", "cm"), ("11.0", "cm")),  # left kidney + spleen
        image("image_04.jpg", ("350", "ml")),                                # bladder: ignored
        image("image_05.jpg", ("7.2", "cm"), ("3.4", "cm"), ("4.1", "cm"), preset="GYN"),  # uterus
        image("image_06.jpg", ("0.8", "cm"), preset="GYN"),                  # endometrium
        image("image_07.jpg", ("3.1", "cm"), ("2.0", "cm"), preset="GYN"),   # right ovary
        image("image_08.jpg", ("2.9", "cm"), ("1.8", "cm"), preset="GYN"),   # left ovary
    ]
    assert by_field(suggest(images, "abdomen_pelvis_female")) == {
        "liver_size": "14.2",
        "spleen_size": "11.0",
        "right_kidney_size": "10.1 x 4.6",
        "left_kidney_size": "10.4 x 4.9",
        "uterus_size": "7.2 x 3.4 x 4.1",
        "endometrium_mm": "8",
        "right_ovary_size": "3.1 x 2.0",
        "left_ovary_size": "2.9 x 1.8",
    }


def test_male_prostate_with_volume():
    images = [image("image_01.jpg", ("4.2", "cm"), ("3.1", "cm"), ("3.5", "cm"), ("22.8", "ml"))]
    assert by_field(suggest(images, "abdomen_pelvis_male")) == {
        "prostate_size": "4.2 x 3.1 x 3.5", "prostate_volume": "22.8",
    }


def test_male_prostate_volume_calculated_without_scanner_volume():
    images = [image("image_01.jpg", ("4.2", "cm"), ("3.1", "cm"), ("3.5", "cm"), preset="GYN")]
    assert by_field(suggest(images, "abdomen_pelvis_male"))["prostate_volume"] == "22.8"


def test_the_same_measurement_saved_twice_counts_once():
    liver = image("image_01.jpg", ("14.2", "cm"))
    twice = [liver, {**liver, "file": "image_02.jpg"}, image("image_03.jpg", ("10.1", "cm"), ("4.6", "cm"))]
    result = by_field(suggest(twice, "abdomen_pelvis_female"))
    assert result["liver_size"] == "14.2" and "spleen_size" not in result


def test_obstetric_reports_get_no_suggestions():
    assert suggest([image("image_01.jpg", ("9.2", "cm"))], "growth_scan") == []


def test_suggestions_come_in_report_order_with_their_image():
    images = [image("image_01.jpg", ("14.2", "cm")), image("image_02.jpg", ("10.1", "cm"), ("4.6", "cm"))]
    result = suggest(images, "abdomen_pelvis_female")
    assert [s["field"] for s in result] == ["liver_size", "right_kidney_size"]
    assert result[0]["image"] == "image_01.jpg" and result[0]["label"] == "Liver"
