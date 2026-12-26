"""Citizenship numbers behind a label OCR misread, or with no label (made-up numbers)."""

import time

import pytest

from likhit.privacy import RedactionMode, redact_text, scan_text


def _assert_only_the_value_goes(text, value, kind="citizenship", mark="CITIZENSHIP-NO"):
    assert scan_text(text)[0][kind] == 1
    out = redact_text(text, mode=RedactionMode.STRICT).text
    assert out == text.replace(value, f"[REDACTED:{mark}]")
    assert scan_text(out)[0][kind] == 0


@pytest.mark.parametrize(
    "value", ["१२३४५६/७८९", "१२-३४-५६-७८९०१", "१२३४५", "123456/78"]
)
@pytest.mark.parametrize(
    "label",
    # Spellings found in published charge sheets on 2026-12-26.
    [
        "ना.नं.",
        "ना नं.",
        "ना. नं.",
        "ना.न.",
        "ना.प.नं.",
        "ना.प.नं",
        "ना.प.न.",
        "ना.प.प्र.नं.",
        "ना.प.प्र.न.",
        "ना.प.प्र.",
        "ना .प.प्र.नं.",
        "ना.पा.नं.",
        "ना.य.न.",
        "ना.प्रा.नं.",
        "ना.प्रा.प्र.नं.",
        "ना.प्.नं.",
        "ना.प्र..नं.",
        "ना.प्र.ना.",
        "ना.प्र.ते.",
        "ना.प्र.ने.",
        "ना.प्र.पु.न.",
        "ना.प्र.न.प.न.",
        "ना.प्र.नम्बर",
        "ना.प्र.प. नम्बर",
        "ना .प्र.नं\U000f000c.",
        "ना-प्र.नं.",
        "ना.प्र-प.नं.",
        "नाप्रप.नम्बर",
        "नां.प्र.नं.",
        "न.प्र.नं.",
        "न.प्र.प.नं.",
        "नत.प्र.नं.",
        "नो.प्र.नं.",
        "ने.प्रा.प.नं.",
        "ला.प्र.नं.",
        "नागरीकता नं.",
        "नागरीकता नम्बर",
        "नागरीकता प्रमाण पत्र नम्बर",
        "नागररकता नं.",
        "नागग रिकता नं.",
        "नगारिकता नम्बर",
        "नागरिकता प्रमाण पत्र नः",
    ],
)
def test_a_number_behind_a_misread_label_is_found_and_removed(label, value):
    _assert_only_the_value_goes(f"राम तामाङ ({label}{value})", value)
    _assert_only_the_value_goes(f"राम तामाङ ({label} {value}, खोटाङ)", value)


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("राम तामाङ (१२-३४-५६-७८९०१, पक्राउ)", "१२-३४-५६-७८९०१"),
        ("| राम तामाङ | 12-34-56-78901 | खोटाङ |", "12-34-56-78901"),
        ("राम तामाङ १२–३४–५६–७८९०", "१२–३४–५६–७८९०"),
        ("राम तामाङ १२-३४- ५६-७८९०१ खोटाङ", "१२-३४- ५६-७८९०१"),
        ("नागरिकता नं. १२-३४-५६-७८९०१", "१२-३४-५६-७८९०१"),
        ("राम तामाङ (ना.नं.\n१२३४५६/७८)", "१२३४५६/७८"),
        ("राम तामाङ (ना.नं.१२३४५६\n७८९)", "१२३४५६\n७८९"),
        ("राम तामाङ (न.प्र.प.नं.१२३४५ ६७८)", "१२३४५ ६७८"),
    ],
)
def test_the_bare_shape_and_split_numbers(text, value):
    _assert_only_the_value_goes(text, value)


@pytest.mark.parametrize("gap", ["\n", " \n", "\n ", "  ", " \n  ", "\r\n"])
@pytest.mark.parametrize("before", ["राम तामाङ (", "राम तामाङ (ना.नं.", "(ना.प्र.नं. "])
def test_a_blank_run_or_line_break_after_a_hyphen(before, gap):
    for value in (
        f"१२-{gap}३४-५६-७८९०१",
        f"१२-३४-{gap}५६-७८९०१",
        f"१२-३४-५६-{gap}७८९०१",
    ):
        _assert_only_the_value_goes(f"{before}{value}, खोटाङ)", value)


@pytest.mark.parametrize("label", ["(ना।प्र.", "ना.नं.", "(नक्षप.नं."])
def test_the_bare_shape_right_after_a_label_dot(label):
    _assert_only_the_value_goes(f"राम तामाङ {label}१२-३४-५६-७८९०१)", "१२-३४-५६-७८९०१")


@pytest.mark.parametrize(
    "after", ["२. राम", "९८०००००००० राम", "२०८०/०१/०२", "१२३४५६/७८९"]
)
def test_a_looser_number_never_joins_the_next_line(after):
    out = redact_text(f"(ना.नं. १२३४५६/७८९-\n{after}", mode=RedactionMode.STRICT).text
    assert out.startswith("(ना.नं. [REDACTED:CITIZENSHIP-NO]-\n")


@pytest.mark.parametrize(
    "label",
    [
        "जन्मदर्ता नं.",
        "जन्म दर्ता प्रमाण पत्र नं.",
        "जन्मदर्ता प्र.प.नं.",
        "जन्म दर्ताको प्र.प.नं.",
        "जन्म द.नं.",
        "ज.द.प्र.नं.",
        "ज.द.नं.",
    ],
)
def test_a_birth_registration_number(label):
    for value in ("१२३४५६७८९०१२३", "१२३४५६/७८९"):
        text = f"राम तामाङ ({label}{value})"
        _assert_only_the_value_goes(text, value, "identity_card", "IDENTITY-CARD-NO")


@pytest.mark.parametrize("label", ["लाईसेन्स नं.", "लाईसन्स नम्बर", "लाइसेन्स नं. "])
def test_a_licence_with_the_driving_licence_shape(label):
    value = "१२-३४-५६७८९०१२"
    text = f"राम तामाङ ({label}{value})"
    _assert_only_the_value_goes(text, value, "driving_licence", "DRIVING-LICENCE-NO")


@pytest.mark.parametrize(
    "text",
    [
        "(नाप १२३४५ वर्ग मिटर)",
        "(नेपाल १२३४५)",
        "(नेपाली रु. १२३४५)",
        "(न.पा. वडा नं. १२३४५)",
        "(न.पा.न. १२३४५)",
        "(नं. १२३४५६)",
        "(नगद १२३४५६)",
        "(नाम १२३४५)",
        "(लागत अनुमान १२३४५६)",
        "(जम्मा तौल १२.३४५)",
        "(जि.पि.एस. १२.३४५६७८)",
        "(ना.नं. २०८०/०१/०२)",
        "(ना.नं. मिति २०८०/०१/०२)",
        "(ना.नं. २०८०/ ०१/ ०२)",
        "(ना.नं. २०८० / ०१ / ०२)",
        "(ना.प.नं. १,२३,४५६)",
        "(ना.न. १२३४५ जना)",
        "ना.नं. १२३४५६",
        "योजना नं. १२३४५६",
        "नागरीकता लिने १२३४५ जना",
        "नागरीकता ऐन २०६३",
        "जन्मदर्ता १२३४५",
        "जन्मदर्ता संख्या १२३४५",
        "लाईसेन्स नं. १२३४५६",
        "चलानी नं. १२-३४-५६",
        "०८०-CR-१२३४",
        "१२-३४-५६-७८९०१-२३",
        "A-१२-३४-५६-७८९०१",
        "५.१२-३४-५६-७८९०१",
        "No.१२-३४-५६-७८९०१",
        "१२-३४-५६-\n\n७८९०१",
        "| १२-३४-५६- |\n| ७८९०१ |",
        "१२-३४-५६-    ७८९०१",
    ],
)
def test_ordinary_words_dates_amounts_and_codes_stay(text):
    counts = scan_text(text)[0]
    for kind in ("citizenship", "identity_card", "driving_licence"):
        assert counts[kind] == 0
    assert redact_text(text, mode=RedactionMode.STRICT).text == text


@pytest.mark.parametrize(
    ("label", "kind", "mark"),
    [
        ("खाता नं.", "bank_account", "BANK-ACCOUNT-NO"),
        ("परिचय पत्र नं.", "identity_card", "IDENTITY-CARD-NO"),
        ("सवारी चालक अनुमति पत्र नं.", "driving_licence", "DRIVING-LICENCE-NO"),
    ],
)
def test_another_labelled_class_keeps_the_same_shape(label, kind, mark):
    text = f"{label} १२-३४-५६-७८९०१"
    counts = scan_text(text)[0]
    assert counts["citizenship"] == 0
    # The bank-account scanner wants an unbroken digit run, so it never counts this one.
    assert counts[kind] == (kind != "bank_account")
    assert redact_text(text, mode=RedactionMode.IDENTIFIERS).text == text
    out = redact_text(text, mode=RedactionMode.STRICT).text
    assert out == f"{label} [REDACTED:{mark}]"


@pytest.mark.parametrize(
    "label", ["(ना", "(ना.", "ना.प्र.", "(ना.प.", "नागरीकता", "नागरीकता नं.", "जन्म दर्ता"]
)
def test_a_long_blank_run_is_not_slow(label):
    start = time.perf_counter()
    scan_text(label + " " * 3000 + "क")
    scan_text((label + " ") * 1000)
    scan_text(label + "१२-  \n  " * 2000)
    assert time.perf_counter() - start < 5
