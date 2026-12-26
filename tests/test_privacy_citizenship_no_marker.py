"""``ना.प्र.प्र. ####/###``: a citizenship label with no number marker (made-up numbers)."""

import time

import pytest

from likhit.privacy import RedactionMode, redact_text, scan_text


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("(ना.प्र.प्र. १२३४/५६७ खोटाङ)", "१२३४/५६७"),
        ("(ना.प्र.प्र १२३४/५६७ खोटाङ)", "१२३४/५६७"),
        ("ना.प्र.प. १२-३४-५६-७८९०१, बाँके", "१२-३४-५६-७८९०१"),
        ("ना. प्र. प्र. १२३४/५६७", "१२३४/५६७"),
        ("ना.प्रर्.प्रर्. १२३४/५६७", "१२३४/५६७"),
        ("ना.प्र.पत्र 1234/567", "1234/567"),
        ("ना.प्र.प्र. १२३४५।", "१२३४५"),
        ("ना.प्र.प्र.ः १२३४/५६७", "१२३४/५६७"),
        ("ना.प्र.प्र. ः १२३४/५६७", "१२३४/५६७"),
        ("ना.प्र.प्र.: १२३४/५६७", "१२३४/५६७"),
        ("राम तामाङ ( ना.प्र.१२३४ सि.पा.)को घटना", "१२३४"),
        # Three digits, ungrouped: old district certificates.
        ("राम तामाङ (ना.प्र.प. १२३)", "१२३"),
        ("(ना.प्र. १२३ खोटाङ)", "१२३"),
        ("ना.प्र.प. १२३, बाँके", "१२३"),
    ],
)
def test_a_number_behind_an_unmarked_label_is_found_and_removed(text, value):
    _assert_only_the_value_goes(text, value)


@pytest.mark.parametrize("value", ["१२३४/५६७", "१२-३४-५६-७८९०१", "१२३४५", "१२३"])
@pytest.mark.parametrize(
    "label",
    # Every spelling found in published charge sheets on 2026-12-26.
    [
        "ना.प्र.प.",
        "ना.प्र.",
        "ना.प्र.नं.",
        "ना.प्र.प",
        "ना.प्र.प.नं.",
        "ना.प्र.प्र.",
        "ना .प्र.प.",
        "ना .प्र.",
        "ना.प्र.नं",
        "ना.प्र.प.नं",
        "ना .प्र.प्र.नं.",
        "ना .प्र.नं. नं.",
        "ना.प्रर्.प.",
        "ना .प्र.प्र.न.",
        "ना.प्रर्.",
        "ना.प्र",
        "ना.प्र.प्र.नं.",
        "ना.प्र.पत्र.",
        "ना.प्र.न.",
        "ना.प्र.प. नं",
        "ना.प्र.प नं",
        "ना.प्र. प.",
        "ना .प्र.प.न",
        "ना .प्रनं.",
        "ना .प्र",
        "ना .प्र.न",
        "ना. प्र.प.",
        "ना.प्र प.",
        "ना .प्रन.",
        "ना . प्र . प .",
    ],
)
def test_every_label_spelling_found_live(label, value):
    _assert_only_the_value_goes(f"राम तामाङ ({label} {value})", value)
    _assert_only_the_value_goes(f"राम तामाङ ({label}{value})", value)


def _assert_only_the_value_goes(text, value):
    assert scan_text(text)[0]["citizenship"] == 1
    out = redact_text(text, mode=RedactionMode.STRICT).text
    assert out == text.replace(value, "[REDACTED:CITIZENSHIP-NO]")
    assert scan_text(out)[0]["citizenship"] == 0


@pytest.mark.parametrize(
    "text",
    [
        "प्रतिवादीको ना.प्र.पत्र पाना ३",
        "प्रतिवादीहरूको ना.प्र.प. पाना १२ ।",
        "ना.प्र. २ प्रति",
        "ना.प्र. १२५ प्रति",
        "ना .प्र.प. १२५ थान",
        "ना.प्र.प. १२५ पाना",
        "ना .प्र. २०६० सालमा लिएको",
        "ना .प्र.नियमावली २०८१",
        "योजना प्रति १२३४ जना",
        "ना.प्र.प्र. २०६० सालमा लिएको",
        "ना.प्र.प्र. जारी मिति २०६०/१/२",
        "ना.प्र.प्र. २०६०।१।२",
        "ना.प्र.नियमावली २०८१",
        "नाप्र १२३४/५६७",
    ],
)
def test_pages_copies_and_dates_stay(text):
    assert scan_text(text)[0]["citizenship"] == 0
    assert redact_text(text, mode=RedactionMode.STRICT).text == text


@pytest.mark.parametrize("label", ["ना", "ना.प्र", "ना.प्र.", "ना.प्र.प."])
def test_a_long_blank_run_after_the_label_is_not_slow(label):
    start = time.perf_counter()
    scan_text(label + " " * 3000 + "क")
    assert time.perf_counter() - start < 5
