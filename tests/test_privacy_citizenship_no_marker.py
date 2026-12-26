"""``ना.प्र.प्र. ####/###``: a citizenship label with no number marker (made-up numbers)."""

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
    ],
)
def test_a_number_behind_an_unmarked_label_is_found_and_removed(text, value):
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
