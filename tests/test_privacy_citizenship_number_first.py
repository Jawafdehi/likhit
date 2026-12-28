"""A citizenship number printed before its label (``123456 नं. को नागरिकता``), JAW-462.

Made-up numbers in the shapes found in court orders and charge sheets.
"""

from __future__ import annotations

import pytest

from likhit.privacy import RedactionMode, placeholders, redact_text
from likhit.privacy.redact import count_rule_values, redact_inline_text
from likhit.privacy.signals import RULE_COUNTED


def _residue(text: str) -> int:
    return count_rule_values(text, RULE_COUNTED["citizenship"])


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("मा १२३४५६ नं. को नागरिकता प्रमाणपत्र लिएको", "१२३४५६"),
        ("आधारमा 27-01-70-12345 नम्बरको नेपाली नागरिकता बनाई", "27-01-70-12345"),
        ("नामको 123456/78 नं.को नेपाली नागरिकताको प्रमाणपत्र", "123456/78"),
        ("झापाबाट ४५।१२३४ नम्बरको नागरिकता निकालेको", "४५।१२३४"),
        ("मेरो 9876 नं. को ना.प्र.प. को सक्कल", "9876"),
        ("लिएको 2046/123 नं. नागरिकता जारी", "2046/123"),
        ("बाट 123456 नं.\nको नेपाली\nनागरिकता लिएको", "123456"),
        ("मिति 27-01-70- 12345 नम्बरको नागरिकता", "27-01-70- 12345"),
        ("भनिएको 12345678 नं. को नागरिकताको सम्बन्धमा जिल्ला", "12345678"),
        ("विवादित 123456 नं. को नागरिकता बदर गरी", "123456"),
        # The next sentence is about a case; the number is still a certificate's.
        ("मा 123456 नं. को नागरिकता लिएको। मुद्दा दायर भयो", "123456"),
        ("मा 123456 नं. को नागरिकता। मुद्दा दायर भयो", "123456"),
        # "Concerned", not "about": the office, not a case.
        ("मा 123456 नं. को नागरिकता सम्बन्धित कार्यालयबाट जारी", "123456"),
        # Punctuation without a space before the number.
        ("थियो।123456 नं. को नागरिकता लिएको", "123456"),
        ("विवरण:-123456 नं. को नागरिकता लिएको", "123456"),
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
        # A case number, not a certificate (the false hit, supreme.079-wh-0218).
        "मागदाबी लिई 079-C1-1234 नं. को नागरिकता सम्बन्धि कसूर",
        "सालको 1234 नं. को नागरिकता सम्बन्धी मुद्दा",
        "सालको 1234 नं. को नागरिकता बदर मुद्दामा",
        "मिति 2067।4।19 नं. को नागरिकता",
        "जम्मा 123456 जनालाई नागरिकता वितरण",
        "वडा नं. 12 नं. को नागरिकता सिफारिस",
        "रु.1,23,456 नं. को नागरिकता",
        "नागरिकता ऐन, 2020 बमोजिम नागरिकता लिएको",
    ],
)
def test_other_numbers_stay(text: str) -> None:
    assert redact_inline_text(text)[0] == text
    assert _residue(text) == 0
