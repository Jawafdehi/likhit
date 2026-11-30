"""A number after a phone label is removed whatever shape OCR left it in (JAW-167).

The pilot over published charge-sheet transcripts found 11 of 884 with a party's phone
number in clear, every one behind `मो.नं.` / `मो.न.`: OCR had misread the number into a shape
that does not open 97/98 (8-11 digits), so `MOBILE` could not see it, and the abbreviated
label was not a phone label, so `phone_labelled` could not either.

All numbers here are synthetic.
"""

from __future__ import annotations

from collections import Counter

import pytest

from likhit.privacy import RedactionMode, redact_text
from likhit.privacy.contact import iter_contact_targets
from likhit.privacy.pdf import _targets
from likhit.privacy.signals import scan_text

STRICT = RedactionMode.STRICT
DIGIT = "0123456789०१२३४५६७८९"


def _digits_left(text: str) -> str:
    return "".join(ch for ch in text if ch in DIGIT)


@pytest.mark.parametrize(
    "text",
    [
        # The pilot's shapes: abbreviated label, misread value, in a party's parenthesis.
        "राम बहादुर (मो.नं. ८४१२३४५६७०) को",
        "राम बहादुर (मो.न. ८४१२३४५६) ले",
        "राम बहादुर (मो.न.\n८४१२३४५६७) ले",
        "राम बहादुर (मो.नं. ८४१२३४५६७०१) ले",
        # Other labels and spellings.
        "मोबाईल नं. ५१२३४५६७",
        "मोवाइल नं. ५१२३४५६७",
        "सम्पर्क नं.: ७१२-३४५६७८",
        "टेलिफोन नं. ०६१ ५२३४५६",
        "फ़ोन: ४१२३४५६",
        "मो.नं.:- ८४१२३४५६७",
        "मो. ८४१२३४५६७०",
        "फो.नं. ४१२३४५६",
        "Mob. 8412345678",
        "Ph. No. 4123456",
        "Contact: 412345",
        # Grouped with spaces: a 0/9 prefix group, or the 3-3-4 grouping.
        "फोन ९८४ १२३ ४५६७",
        "मो.नं. ८८४ १२३ ४५६७",
        "Phone: 01 4123456",
        # A country code before a grouped number (review, #152).
        "Mobile: +977 ८८४ १२३ ४५६७",
        # The glyph-layer form of नं. (`र्नं.`), as the PDF path reads it.
        "मो.र्नं. ८४१२३४५६७",
    ],
)
def test_a_labelled_phone_of_any_shape_is_removed(text):
    result = redact_text(text, mode=STRICT)
    assert "[REDACTED:PHONE-NO]" in result.text, text
    assert not _digits_left(result.text), text
    # The label stays: a transcript that says a phone number was removed is evidence.
    assert scan_text(text)[0]["phone_labelled"] >= 1, text
    assert scan_text(result.text)[0]["phone_labelled"] == 0, text


def test_a_labelled_list_removes_each_number_even_beside_a_nepali_mobile():
    """🛑 As one span, `८४१…/९८५…` overlapped the second number that `MOBILE` takes first,
    and the overlap guard refused the whole list -- the misread first number stayed."""

    for text in (
        "मो.नं. ८४१२३४५६७/९८५१२३४५६७",
        "मो.नं. ९८५१२३४५६७/८४१२३४५६७",
        "फोन नं. ०१-४२००३५७, ४२००३६२",
        # Every list member takes any shape a first number may (review, #152).
        "मो. ८४१२३४५६७ / ८८४ १२३ ४५६७",
        "Mobile: 8412345678, +91 9971766006",
    ):
        result = redact_text(text, mode=STRICT)
        assert result.text.count("[REDACTED:PHONE-NO]") == 2, text
        assert not _digits_left(result.text), text


@pytest.mark.parametrize(
    "text",
    [
        "मो.नं. २०८१/०१/०२",  # a date after the label
        "फोन: 2081-01-02",
        "फोन ०८१-०८२",  # a fiscal year
        "Phone: +977 2081-01-02",  # a date after a country code (review, #152)
        "फोन: +९७७ ०८१-०८२",  # a fiscal year after a country code
        "Phone: 2075 2076",  # two short runs are not a number
        "फोन खर्च रु. १२३४५६७",  # a different word between label and figure
        "सम्पर्क ५००००० रुपैयाँ",  # an amount
        "सम्पर्क १२३४५६ जना",  # a count
        "सं. २०८१०१०२",  # संवत्, not a phone label
        "मो. रहमान १२३४५६७",  # मो. (Mohammad) before a name
        "मोटर नं. १२३४५६७",  # a vehicle, not a phone
        "मोहन १२३४५६७८",
        "को मो.ना. १२३४५६७",
        "फोन नं.:\n\n\n२०७५०१२३",  # more than one line break
        "Telecom 1234567",
        "फोन नं. १२३४५",  # five digits is below the floor
        "Phone: 0 12",  # a grouped value below the floor
        "Phone: 0 12 3 456",  # the floor counts only the groups the value takes
        "Phone: 0 12 34",  # three groups, five digits
        "Phone: ०१२ ३४५ ६७८९ रुपैयाँ",  # an amount is not cut to a shorter grouping
        "Phone: ०१२ ३४५ ६७८९.५०",  # nor is a decimal figure
        "Phone: ०१२ ३४५ ६७८९ %",  # nor a percentage
        "फोन: १२३४५६.५० भयो",  # a decimal figure
        "सम्पर्क १२३४५६७ %",  # a percentage
        "सम्पर्क १२३४५६७ प्रतिशत",
        "Phone: 123456789012345-6",  # longer than 15 digits, hyphen or not
        "मो.\n\nनं. ८४१२३४५६७",  # the suffix may not cross line breaks either
    ],
)
def test_what_follows_a_phone_label_but_is_not_a_phone_is_kept(text):
    result = redact_text(text, mode=STRICT)
    assert result.text == text, text
    assert scan_text(text)[0]["phone_labelled"] == 0, text


@pytest.mark.parametrize(
    ("text", "kept"),
    [
        ("फोन नं.: ८४१२३४५६७० २०७५", "२०७५"),
        ("मो.नं. ८४१२३४५६७ मिति २०८१/०१/०२", "२०८१/०१/०२"),
        ("Phone: 1234567 2075 2076", "2075 2076"),
        ("फोन ०६१ ५२३४५६ २०७५", "२०७५"),
        ("मो.नं. ८४१२३४५६७, 2075", "2075"),
    ],
)
def test_the_value_stops_at_the_number(text, kept):
    result = redact_text(text, mode=STRICT)
    assert result.text.count("[REDACTED:PHONE-NO]") == 1, text
    assert result.text.endswith(kept), text


@pytest.mark.parametrize(
    "text",
    [
        "मो.नं. ८४१२३४५६७ रुकुम",  # a place starting with रु
        "फोन: ८४१२३४५६७ रुपेश",  # a name starting with रु
        "मो.नं. ८४१२३४५६७ जनार्दन",  # a name starting with जना
    ],
)
def test_an_amount_word_must_be_whole_to_refuse_a_phone(text):
    result = redact_text(text, mode=STRICT)
    assert result.text.count("[REDACTED:PHONE-NO]") == 1, text
    assert not _digits_left(result.text), text


def test_an_amount_after_a_listed_phone_does_not_unmask_the_phone():
    """The amount exclusion is per list member: a trailing amount ends the list, it does
    not reject the phone before it (review, #152)."""

    text = "मो.नं. ८४१२३४५६७, ५००००० रुपैयाँ"
    result = redact_text(text, mode=STRICT)
    assert result.text == "मो.नं. [REDACTED:PHONE-NO], ५००००० रुपैयाँ"
    for amount in ("रु. ५०००", "रु ५०००"):
        text = f"फोन ८४१२३४५६७, १२३४५६ {amount}"
        assert "[REDACTED:PHONE-NO]" in redact_text(text, mode=STRICT).text, text


def test_the_pdf_path_targets_the_same_value():
    """The PDF redactor reads the glyph layer through the same contact targets."""

    text = "राम बहादुर (मो.र्नं. ८४१२३४५६७०) को"
    start = text.index("८")
    targets = _targets(text, STRICT, Counter())
    assert any(t.start <= start and t.end >= start + 10 for t in targets)
    stats = Counter()
    assert len(list(iter_contact_targets(text, stats))) == 1
    assert stats["phone_labelled_targeted"] == 1
