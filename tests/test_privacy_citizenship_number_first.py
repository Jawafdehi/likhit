"""A citizenship number printed before its label (``१२३४५६ नं. को नागरिकता``).

Every number here is made up: counting-up or repeated digits, never copied from a document.
"""

from __future__ import annotations

import pytest

from likhit.privacy import RedactionMode, placeholders, redact_text
from likhit.privacy.redact import count_rule_values, redact_inline_text
from likhit.privacy.signals import RULE_COUNTED, scan_text


def _residue(text: str) -> int:
    return count_rule_values(text, RULE_COUNTED["citizenship"])


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("मा १२३४५६ नं. को नागरिकता प्रमाणपत्र लिएको", "१२३४५६"),
        ("मा 123456 नं. को नागरिकता प्रमाणपत्र लिएको", "123456"),
        ("आधारमा १२-३४-५६-७८९०१ नम्बरको नेपाली नागरिकता बनाई", "१२-३४-५६-७८९०१"),
        ("नामको १२३४५६/७८ नं.को नेपाली नागरिकताको प्रमाणपत्र", "१२३४५६/७८"),
        ("जिल्लाबाट १२।३४५६ नम्बरको नागरिकता निकालेको", "१२।३४५६"),
        ("मेरो १२३४ नं. को ना.प्र.प. को सक्कल", "१२३४"),
        ("लिएको १२३४/५६७ नं. नागरिकता जारी", "१२३४/५६७"),
        ("बाट १२३४५६ नं.\nको नेपाली\nनागरिकता लिएको", "१२३४५६"),
        ("मिति १२-३४-५६- ७८९०१ नम्बरको नागरिकता", "१२-३४-५६- ७८९०१"),
        ("विवादित १२३४५६ नं. को नागरिकता बदर गरी", "१२३४५६"),
        # The next sentence is about a case; the number is still a certificate's.
        ("मा १२३४५६ नं. को नागरिकता लिएको। मुद्दा दायर भयो", "१२३४५६"),
        ("मा १२३४५६ नं. को नागरिकता। मुद्दा दायर भयो", "१२३४५६"),
        # "Concerned", not "about": the office, not a case.
        ("मा १२३४५६ नं. को नागरिकता सम्बन्धित कार्यालयबाट जारी", "१२३४५६"),
        # Punctuation without a space before the number.
        ("थियो।१२३४५६ नं. को नागरिकता लिएको", "१२३४५६"),
        ("विवरण:-१२३४५६ नं. को नागरिकता लिएको", "१२३४५६"),
        # The sentence before it ends in a number, which stays.
        ("रकम रु.५०००। १२३४५६ नं. को नागरिकता लिएको", "१२३४५६"),
        ("मिति २०२०। १२३४५६ नं. को नागरिकता लिएको", "१२३४५६"),
        # Read whole, whatever the spacing around its separator.
        ("मा १२३४५६/  ७८९० नं. को नागरिकता लिएको", "१२३४५६/  ७८९०"),
        ("मा १२३४५६ - ७८९० नं. को नागरिकता लिएको", "१२३४५६ - ७८९०"),
        ("मा १२३४५६/\n७८९० नं. को नागरिकता लिएको", "१२३४५६/\n७८९०"),
        ("मा १२३४५६\n/७८९० नं. को नागरिकता लिएको", "१२३४५६\n/७८९०"),
        # A dash that opens a line is a bullet.
        ("रकम ५०००\n- १२३४५६ नं. को नागरिकता लिएको", "१२३४५६"),
        # A date joined on by a dash goes too, rather than keeping the number.
        (
            "मिति २०११/११/११ - १२-३४-५६-७८९०१ नं. को नागरिकता",
            "२०११/११/११ - १२-३४-५६-७८९०१",
        ),
        ("मा १२३ नं. को नागरिकता लिएको", "१२३"),
        ("मा १२३४५६ नं. को नागरिकता लिई मुद्दा दायर भयो", "१२३४५६"),
        # About the certificate, but no case is named.
        ("मा १२३४५६ नं. को नागरिकता सम्बन्धी कागजात", "१२३४५६"),
        ("मा १२३४५६ नं. को नागरिकता प्रमाणपत्र सम्बन्धी कागजात", "१२३४५६"),
    ],
)
def test_a_number_before_its_label_is_removed(text: str, value: str) -> None:
    assert _residue(text) == 1

    redacted, journal, _ = redact_inline_text(text)

    assert redacted == text.replace(value, placeholders.CITIZENSHIP)
    assert [row["kind"] for row in journal] == ["citizenship"]
    assert _residue(redacted) == 0
    assert redact_text(redacted, mode=RedactionMode.STRICT).text == redacted


@pytest.mark.parametrize(
    "text",
    [
        # Case numbers whose subject is citizenship, not certificates.
        "मागदाबी लिई ०००-C1-१२३४ नं. को नागरिकता सम्बन्धि कसूर",
        "सालको १२३४ नं. को नागरिकता सम्बन्धी मुद्दा",
        "सालको १२३४ नं. को नागरिकता बदर मुद्दामा",
        "सालको १२३४ नं. को नागरिकता प्रमाणपत्र सम्बन्धी मुद्दा",
        "सालको १२३४ नं. को नागरिकता प्रमाण पत्र सम्बन्धी कसूर",
        "सालको १२३४ नं. को नागरिकता प्रमाणपत्र बदर मुद्दा",
        "मिति २०११।१।११ नं. को नागरिकता",
        "मिति २०११- १- ११ नं. को नागरिकता",
        "मिति २०११-१- ११ नं. को नागरिकता",
        "मिति २०११- १-११ नं. को नागरिकता",
        "मिति २०११/  १/११ नं. को नागरिकता",
        "मिति ११/१२/२०११ नं. को नागरिकता",
        "मिति ११ / १२ / २०११ नं. को नागरिकता",
        "सालको १२३४ नं. को नागरिकता बदर सम्बन्धी मुद्दा",
        "जम्मा १२३४५६ जनालाई नागरिकता वितरण",
        "वडा नं. १२ नं. को नागरिकता सिफारिस",
        "रु.१,२३,४५६ नं. को नागरिकता",
        "नागरिकता ऐन, २०२० बमोजिम नागरिकता लिएको",
    ],
)
def test_other_numbers_stay(text: str) -> None:
    assert redact_inline_text(text)[0] == text
    assert _residue(text) == 0


@pytest.mark.parametrize(
    "text",
    ["नागरिकता नं. १२३४५६ नं. को नागरिकता", "नागरिकता नं. १२-३४-५६-७८९०१ नं. को नागरिकता"],
)
def test_a_number_between_two_labels_is_counted_once(text: str) -> None:
    assert scan_text(text)[0]["citizenship"] == 1
    assert scan_text(redact_inline_text(text)[0])[0]["citizenship"] == 0
