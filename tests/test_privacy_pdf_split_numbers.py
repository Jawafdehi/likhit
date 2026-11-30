"""Personal numbers printed split over lines or table cells, and transcripts that repeat a
value more often than the document prints it (JAW-167 group C).

``locate_value`` places an exact value whose digit groups the page splits over lines or
table cells (whitespace, a line break, a cell gap -- Devanagari, Latin or mixed digits);
``redact_pdf(unplaced_fallback=...)`` no longer holds a document only because its
unanchored transcript has more copies of a value than the document prints, when every
printed copy is burned and nothing else on any page shows it.

All values are synthetic (the repo is public).
"""

# ruff: noqa: F811 - pytest injects the imported `stub_ocr` fixture by parameter name

from __future__ import annotations

import fitz
import pytest

from likhit.privacy import RedactionMode, redact_pdf
from likhit.privacy import pdf as pdf_module
from likhit.privacy import pdf_ocr
from likhit.privacy.pdf_ocr import (
    GuidedNeeds,
    Locator,
    composite_parts,
    locate_value,
    split_value_blocks,
    transcript_removed_values,
)
from tests.test_privacy_pdf_ocr import (
    PLAIN_LINE,
    _black_share,
    _pages,
    _read_what_is_visible,
    _scan_of,
    _vector_page_doc,
)
from tests.test_privacy_pdf_ocr import stub_ocr  # noqa: F401 - the fixture

MOBILE = "९८५१२३४५६७"
OTHER_MOBILE = "९८४१७६५४३२"
ACCOUNT = "०१२३४५६७८९०१२३४५"  # 17 digits
H = 10.0  # glyph height of the synthetic locators
W = 6.0  # glyph advance


def _rows(*rows: list[tuple[float, str]]) -> Locator:
    """A glyph map: each row is ``[(x, text), ...]`` -- cells of ONE printed row; every
    cell is its own text line (as a PDF's text layer puts table cells), in order."""

    text: list[str] = []
    rects: list = []
    for n, row in enumerate(rows):
        y = 100 + n * 2 * H
        for x, cell in row:
            for k, ch in enumerate(cell):
                text.append(ch)
                rects.append(fitz.Rect(x + k * W, y, x + (k + 1) * W, y + H))
            text.append("\n")
            rects.append(None)
    return Locator("".join(text), rects, ocr=False)


def _lines(*lines: str) -> Locator:
    return _rows(*[[(72.0, line)] for line in lines])


def _found(loc: Locator, value: str) -> list[str]:
    return [loc.text[s:e] for s, e in locate_value(loc, value, approximate=False)]


# ------------------------------------------------------------------- split over lines
def test_a_column_of_numbers_each_wrapped_once_places_every_one():
    # A narrow table cell: every mobile wraps 5 + 5, and the line before and after each
    # one is another number's fragment, not this one's.
    loc = _lines(
        "मोबाइल नं.",
        MOBILE[:5],
        MOBILE[5:],
        OTHER_MOBILE[:5],
        OTHER_MOBILE[5:],
        MOBILE[:5],
        MOBILE[5:],
    )
    assert len(_found(loc, MOBILE)) == 2
    assert len(_found(loc, OTHER_MOBILE)) == 1


def test_a_short_stray_tail_after_a_wrap_still_glues():
    # `98512` / `34567` / `7`: the next line is a one-digit tail -- an 11-digit number.
    loc = _lines("मोबाइल नं.", MOBILE[:5], MOBILE[5:], "७", "कमल कमल")
    assert _found(loc, MOBILE) == []


def test_a_longer_numbers_wrapped_tail_is_not_a_column():
    # `98512` / `34567` / `89012`, then text: one 15-digit number, not a column of
    # 10-digit ones (pr-agent on likhit#150). The next line must be another number
    # wrapped the same way, line for line.
    loc = _lines("खाता नं.", MOBILE[:5], MOBILE[5:], "८९०१२", "कमल कमल")
    assert _found(loc, MOBILE) == []
    # ...nor a neighbour block of a different shape.
    loc = _lines("मोबाइल नं.", MOBILE[:5], MOBILE[5:], "८९०१", "२३४५६७", "कमल")
    assert _found(loc, MOBILE) == []


def test_a_column_of_numbers_wrapped_after_a_printed_separator_is_no_sibling():
    # `98512` / `34567` / `12345/` / `67890`: the next lines are a number wrapped after a
    # printed slash, not bare like the match -- no column, so the match still glues to
    # the neighbouring digits (CodeRabbit on likhit#150).
    loc = _lines("मोबाइल नं.", MOBILE[:5], MOBILE[5:], "१२३४५/", "६७८९०", "कमल कमल")
    assert _found(loc, MOBILE) == []
    loc = _lines("मोबाइल नं.", MOBILE[:5], MOBILE[5:], "१२३४५", "/६७८९०", "कमल कमल")
    assert _found(loc, MOBILE) == []
    # The bare-wrapped column still places.
    loc = _lines("मोबाइल नं.", MOBILE[:5], MOBILE[5:], "१२३४५", "६७८९०", "कमल कमल")
    assert len(_found(loc, MOBILE)) == 1


def test_a_long_value_may_wrap_several_times():
    loc = _lines("खाता नं.", ACCOUNT[:5], ACCOUNT[5:10], ACCOUNT[10:14], ACCOUNT[14:])
    assert len(_found(loc, ACCOUNT)) == 1


def test_a_seven_digit_value_still_wraps_only_once():
    value = "१२३४५६७"
    loc = _lines("राहदानी नं.", value[:3], value[3:5], value[5:], "कमल")
    assert _found(loc, value) == []


def test_mixed_latin_and_devanagari_digits_split_over_lines():
    loc = _lines("Mobile no.", "98512", "३४५६७", "कमल")
    assert len(_found(loc, MOBILE)) == 1


def test_a_wrap_through_words_is_still_two_fields():
    loc = _lines(f"रकम {MOBILE[:5]} कमल", f"कमल {MOBILE[5:]} बुझेको")
    assert _found(loc, MOBILE) == []


# -------------------------------------------------------------------- split over cells
def test_a_number_split_over_two_cells_of_one_row():
    # Two cells of one printed row; the text layer puts a line break between them.
    loc = _rows([(72.0, "मोबाइल"), (150.0, MOBILE[:5]), (200.0, MOBILE[5:])])
    assert len(_found(loc, MOBILE)) == 1


def test_a_wide_blank_run_on_one_line_is_a_cell_gap():
    loc = _lines(f"मोबाइल नं. {MOBILE[:5]}       {MOBILE[5:]}")
    assert len(_found(loc, MOBILE)) == 1


def test_a_digit_glued_on_by_the_text_layer_but_a_cell_away_is_not_this_number():
    # Row: S.N. "३" in its own cell, then the mobile -- and the text layer runs them
    # together with nothing between. The page prints them two glyph heights apart.
    loc = _rows([(72.0, "३"), (72.0 + W + 2 * H, MOBILE)])
    flat = Locator(loc.text.replace("\n", "", 1), loc.rects[:1] + loc.rects[2:], False)
    assert flat.text.startswith("३" + MOBILE)
    assert len(_found(flat, MOBILE)) == 1


def test_a_digit_glued_on_and_printed_beside_it_is_a_longer_number():
    loc = _lines("३" + MOBILE)
    assert _found(loc, MOBILE) == []


def test_a_neighbour_number_in_the_next_cell_does_not_glue_a_wrapped_value():
    # The mobile wraps in its cell; the cell to its right on the same row starts with a
    # digit (a different column).
    loc = _rows(
        [(72.0, MOBILE[:5])],
        [(72.0, MOBILE[5:]), (72.0 + 6 * W + H, "१२३४")],
    )
    assert len(_found(loc, MOBILE)) == 1


def test_short_values_never_split():
    loc = _lines("ना.प्र.नं. १२", "३४५")
    assert _found(loc, "१२३४५") == []


# ------------------------------------------------------------------------- composites
def test_a_list_of_passports_is_placed_part_by_part():
    value = "१२३४५६७, २३४५६७८९ र ३४५६७८९०"
    assert composite_parts("PASSPORT-NO", value) == [
        "१२३४५६७",
        "२३४५६७८९",
        "३४५६७८९०",
    ]
    loc = _lines("राहदानी नं. १२३४५६७, २३४५६७८९", "र ३४५६७८९० बुझेको")
    placed = pdf_ocr.place_guided_values([("PASSPORT-NO", value)], [loc])
    assert placed.placed == 1 and placed.unplaced == []


def test_a_passport_is_never_cut_into_fragments():
    assert composite_parts("PASSPORT-NO", "१२३, ४५६७") is None
    assert composite_parts("PASSPORT-NO", "१२३४५६७") is None


def test_two_phones_joined_by_a_list_word_with_no_spaces():
    value = "०१-४४१२३४५र०१-५५१२३४५"
    assert composite_parts("PHONE-NO", value) == ["०१-४४१२३४५", "०१-५५१२३४५"]
    # A word that only contains र is not cut.
    assert composite_parts("PHONE-NO", "९८५१२३४५६७ नगर") is None


# --------------------------------------------------------------- transcript blocks
def test_a_value_spanning_a_blank_line_is_two_values_and_a_row_number_is_dropped():
    assert split_value_blocks([("BANK-ACCOUNT-NO", f"१\n\n{ACCOUNT}")]) == [
        ("BANK-ACCOUNT-NO", ACCOUNT)
    ]
    assert split_value_blocks([("BANK-ACCOUNT-NO", f"{ACCOUNT}\n \n१२")]) == [
        ("BANK-ACCOUNT-NO", ACCOUNT)
    ]
    # A value no page could place, and that identifies nobody, is not guided at all.
    assert split_value_blocks([("PHONE-NO", "र"), ("CITIZENSHIP-NO", "१२")]) == []
    assert split_value_blocks([("EMAIL", "ann@example.com")]) == [
        ("EMAIL", "ann@example.com")
    ]
    # A single line break is not a block boundary.
    assert split_value_blocks([("CITIZENSHIP-NO", "१२३४\n५६")]) == [
        ("CITIZENSHIP-NO", "१२३४\n५६")
    ]


def test_transcript_values_keep_whole_values_whole():
    text = f"सम्पर्क नं. {MOBILE} बुझेको\n"
    assert transcript_removed_values(text, RedactionMode.STRICT) == [
        ("PHONE-NO", MOBILE)
    ]
    needs = GuidedNeeds.of([("PHONE-NO", MOBILE)])
    assert needs.needed[pdf_ocr.match_key(MOBILE)] == 1


# ------------------------------------------------------------- transcript surplus
MOBILE_LINE = f"सम्पर्क नं. {MOBILE}"
TWICE = f"{MOBILE_LINE}\n{PLAIN_LINE}\n{MOBILE_LINE}\n"


def _redact(src, out, **kwargs):
    return redact_pdf(src, out, mode=RedactionMode.STRICT, ocr=True, **kwargs)


@pytest.mark.parametrize("level", ["line", "page"])
def test_a_transcript_with_more_copies_than_the_document_prints_is_not_held(
    tmp_path, stub_ocr, level
):
    doc = _vector_page_doc([PLAIN_LINE, MOBILE_LINE, PLAIN_LINE])
    src = tmp_path / "once.pdf"
    doc.save(src)
    glyphs = pdf_module.page_glyph_map(doc[0])
    stub_ocr(Locator(*glyphs, ocr=True))
    out = tmp_path / "out.pdf"

    report = _redact(src, out, transcript=TWICE, unplaced_fallback=level)

    assert report.unplaced == []
    assert report.withheld_pages == []
    assert report.transcript_surplus == [
        {"kind": "PHONE-NO", "shape": "##########", "placed": 1, "transcript": 2}
    ]
    assert MOBILE not in repr(report.as_dict())
    loc = Locator(*glyphs, ocr=False)
    start = loc.text.index(MOBILE)
    box = fitz.Rect(loc.rects[start])
    for r in loc.rects[start : start + len(MOBILE)]:
        box |= r
    assert _black_share(out, box) > 0.9


@pytest.mark.parametrize("level", ["line", "page"])
def test_a_list_whose_members_are_printed_and_credited_alone_is_a_surplus(
    tmp_path, stub_ocr, level
):
    # The transcript has the pair `A र B` AND each number on its own; the document prints
    # the pair once. That one print is credited to the standalone values, so the pair
    # has no print left -- but every member is printed and burned, and nothing else
    # shows any of it: the transcript repeats it (082-cr-0135 on the live dry run).
    pair = f"सम्पर्क नं. {MOBILE} र {OTHER_MOBILE} बुझेको"
    doc = _vector_page_doc([PLAIN_LINE, pair, PLAIN_LINE])
    src = tmp_path / "pair.pdf"
    doc.save(src)
    glyphs = pdf_module.page_glyph_map(doc[0])
    stub_ocr(Locator(*glyphs, ocr=True))
    transcript = (
        f"{pair}\n{PLAIN_LINE}\nमोबाइल नं. {MOBILE} बुझेको\n"
        f"मोबाइल नं. {OTHER_MOBILE} बुझेको\n"
    )
    out = tmp_path / "out.pdf"

    report = _redact(src, out, transcript=transcript, unplaced_fallback=level)

    assert report.unplaced == []
    assert report.withheld_pages == []
    assert [s["shape"] for s in report.transcript_surplus] == [
        "########## # ##########"
    ]
    loc = Locator(*glyphs, ocr=False)
    for value in (MOBILE, OTHER_MOBILE):
        start = loc.text.index(value)
        box = fitz.Rect(loc.rects[start])
        for r in loc.rects[start : start + len(value)]:
            box |= r
        assert _black_share(out, box) > 0.9


def test_a_list_with_a_member_the_document_never_prints_is_still_held(
    tmp_path, stub_ocr
):
    pair = f"सम्पर्क नं. {MOBILE} र {OTHER_MOBILE} बुझेको"
    doc = _vector_page_doc([PLAIN_LINE, f"मोबाइल नं. {MOBILE} बुझेको", PLAIN_LINE])
    src = tmp_path / "half.pdf"
    doc.save(src)
    stub_ocr(Locator(*pdf_module.page_glyph_map(doc[0]), ocr=True))
    transcript = f"{pair}\nमोबाइल नं. {MOBILE} बुझेको\n"

    dry = _redact(
        src, None, dry_run=True, transcript=transcript, unplaced_fallback="page"
    )

    assert dry.transcript_surplus == []
    assert len(dry.unplaced) == 1


def test_a_list_surplus_is_not_assumed_when_a_page_shows_part_of_one_member(
    tmp_path, stub_ocr
):
    # A page shows half of ONE member (`98417` then other digits). Too short a run to
    # share with the joined digits of the whole list, so only a member-by-member check
    # sees it: the list is not a surplus, and that page is withheld (CodeRabbit on
    # likhit#150).
    pair = f"सम्पर्क नं. {MOBILE} र {OTHER_MOBILE} बुझेको"
    partial = f"सम्पर्क नं. {OTHER_MOBILE[:6]}0000"
    scan, scan_loc = _scan_of([partial])
    doc = _pages(_vector_page_doc([PLAIN_LINE, pair]), fitz.open("pdf", scan))
    src = tmp_path / "pair-partial.pdf"
    doc.save(src)
    vector = Locator(*pdf_module.page_glyph_map(doc[0]), ocr=True)

    def read(page, _calls):
        return vector if page.number == 0 else scan_loc

    stub_ocr(read)
    transcript = (
        f"{pair}\n{PLAIN_LINE}\nमोबाइल नं. {MOBILE} बुझेको\n"
        f"मोबाइल नं. {OTHER_MOBILE} बुझेको\n"
    )
    dry = _redact(
        src, None, dry_run=True, transcript=transcript, unplaced_fallback="page"
    )

    assert dry.transcript_surplus == []
    # Not published on the surplus rule: the page showing part of the member is
    # withheld (the other member is printed and burned everywhere).
    assert dry.unplaced == []
    assert dry.withheld_pages == [2]


def test_page_fallback_withholds_a_page_showing_part_of_one_list_member_too(
    tmp_path, stub_ocr
):
    # One page shares a long run with the joined list digits; ANOTHER shows only six
    # digits of one member, too short for the whole list to name it. Both are withheld,
    # not only the first (CodeRabbit on likhit#150).
    pair = f"सम्पर्क नं. {MOBILE} र {OTHER_MOBILE} बुझेको"
    joined, joined_loc = _scan_of([f"सम्पर्क नं. {MOBILE}{OTHER_MOBILE[:2]}"])
    member, member_loc = _scan_of([f"सम्पर्क नं. {OTHER_MOBILE[:6]}0000"])
    doc = _pages(
        _vector_page_doc([PLAIN_LINE]),
        fitz.open("pdf", joined),
        fitz.open("pdf", member),
    )
    src = tmp_path / "two-partials.pdf"
    doc.save(src)
    vector = Locator(*pdf_module.page_glyph_map(doc[0]), ocr=True)

    def read(page, _calls):
        return [vector, joined_loc, member_loc][page.number]

    stub_ocr(read)
    dry = _redact(
        src, None, dry_run=True, transcript=f"{pair}\n", unplaced_fallback="page"
    )

    assert dry.unplaced == []
    assert dry.withheld_pages == [2, 3]


def test_a_list_member_neither_shown_nor_placed_keeps_the_list_held(tmp_path, stub_ocr):
    # Part of one member shows on a page, the other member is printed nowhere: no page
    # can be withheld for it, so the list stays held.
    pair = f"सम्पर्क नं. {MOBILE} र {OTHER_MOBILE} बुझेको"
    member, member_loc = _scan_of([f"सम्पर्क नं. {OTHER_MOBILE[:6]}0000"])
    doc = _pages(_vector_page_doc([PLAIN_LINE, PLAIN_LINE]), fitz.open("pdf", member))
    src = tmp_path / "one-member.pdf"
    doc.save(src)
    vector = Locator(*pdf_module.page_glyph_map(doc[0]), ocr=True)

    def read(page, _calls):
        return vector if page.number == 0 else member_loc

    stub_ocr(read)
    dry = _redact(
        src, None, dry_run=True, transcript=f"{pair}\n", unplaced_fallback="page"
    )

    assert dry.withheld_pages == []
    assert len(dry.unplaced) == 1


def test_every_list_form_of_one_match_key_is_checked_before_a_surplus(
    tmp_path, stub_ocr, monkeypatch
):
    # Two list forms with the same digits (one match key), split differently:
    # `A र B` and `A[:7] र A[7:]B`. A page shows seven digits of the second form's
    # member that straddle the first form's boundary -- too short for either of the
    # first form's members or its whole. Checking only one representative published
    # it (pr-agent on likhit#150); every form is checked, and the value stays held.
    first = ("PHONE-NO", f"{MOBILE} र {OTHER_MOBILE}")
    second = ("PHONE-NO", f"{MOBILE[:7]} र {MOBILE[7:]}{OTHER_MOBILE}")
    assert pdf_ocr.match_key(first[1]) == pdf_ocr.match_key(second[1])
    values = [first, second, ("PHONE-NO", MOBILE), ("PHONE-NO", OTHER_MOBILE)]
    monkeypatch.setattr(pdf_ocr, "transcript_removed_values", lambda *_a: values)
    pair = f"सम्पर्क नं. {MOBILE} र {OTHER_MOBILE} बुझेको"
    straddle, straddle_loc = _scan_of([f"कमल कमल {MOBILE[7:]}{OTHER_MOBILE[:4]}"])
    doc = _pages(_vector_page_doc([PLAIN_LINE, pair]), fitz.open("pdf", straddle))
    src = tmp_path / "forms.pdf"
    doc.save(src)
    vector = Locator(*pdf_module.page_glyph_map(doc[0]), ocr=True)

    def read(page, _calls):
        return vector if page.number == 0 else straddle_loc

    stub_ocr(read)
    dry = _redact(src, None, dry_run=True, transcript="x\n", unplaced_fallback="page")

    assert dry.transcript_surplus == []
    assert dry.unplaced


def test_the_residue_pass_looks_for_every_list_form_with_the_same_digits():
    # `111…; 222…` and `111…1; 22…` share their digits (one match key) but not their
    # members: both forms are kept for the residue read (CodeRabbit on likhit#150).
    guidance = pdf_module._Guidance("", RedactionMode.STRICT)
    first = ("BANK-ACCOUNT-NO", "१११११११११; २२२२२२२२२२२")
    second = ("BANK-ACCOUNT-NO", "१११११११११२; २२२२२२२२२२")
    guidance.values = [first, second, first]
    assert guidance.all_values(1) == [first, second]
    loc = _lines("खाता नं. १११११११११ बुझेको")
    spans = pdf_module._guided_residue(loc, guidance.all_values(1))
    assert [loc.text[s:e] for s, e in spans] == ["१११११११११"]


def test_a_surplus_is_not_assumed_when_another_page_shows_part_of_the_value(
    tmp_path, stub_ocr
):
    # The second copy is printed garbled on a scan (half its digits readable): that page
    # is withheld, as before -- the surplus rule does not swallow it.
    partial = f"सम्पर्क नं. {MOBILE[:6]}0000"
    scan, scan_loc = _scan_of([partial])
    doc = _pages(_vector_page_doc([MOBILE_LINE, PLAIN_LINE]), fitz.open("pdf", scan))
    src = tmp_path / "two.pdf"
    doc.save(src)
    vector = Locator(*pdf_module.page_glyph_map(doc[0]), ocr=True)

    def read(page, _calls):
        return vector if page.number == 0 else scan_loc

    stub_ocr(read)
    dry = _redact(src, None, dry_run=True, transcript=TWICE, unplaced_fallback="page")

    assert dry.transcript_surplus == []
    assert dry.withheld_pages == [2]


def test_a_value_the_document_never_prints_is_still_held(tmp_path, stub_ocr):
    doc = _vector_page_doc([PLAIN_LINE])
    src = tmp_path / "none.pdf"
    doc.save(src)
    stub_ocr(Locator(*pdf_module.page_glyph_map(doc[0]), ocr=True))
    dry = _redact(src, None, dry_run=True, transcript=TWICE, unplaced_fallback="page")

    assert dry.transcript_surplus == []
    assert [u["fallback"] for u in dry.unplaced] == ["no page shows part of it"] * 2


def test_a_surplus_is_never_assumed_in_a_document_with_a_legacy_font_page(
    tmp_path, stub_ocr
):
    # OCR cannot read a Preeti page's digits, so "no read shows it" is no evidence there.
    doc = _vector_page_doc([MOBILE_LINE, PLAIN_LINE])
    legacy = fitz.open()
    legacy.new_page().insert_text((72, 90), ";Dks{ g+= (*%!@#$%^&", fontname="helv")
    doc = _pages(doc, legacy)
    src = tmp_path / "legacy.pdf"
    doc.save(src)
    vector = Locator(*pdf_module.page_glyph_map(doc[0]), ocr=True)
    blank = Locator("कमल\n", [fitz.Rect(0, 0, 5, 5)] * 3 + [None], ocr=True)
    stub_ocr(lambda page, _calls: vector if page.number == 0 else blank)
    dry = _redact(src, None, dry_run=True, transcript=TWICE, unplaced_fallback="line")

    assert dry.transcript_surplus == []
    assert len(dry.unplaced) == 1


def test_the_residue_pass_burns_a_further_print_of_a_value_placed_elsewhere(
    tmp_path, stub_ocr
):
    # Page 1 prints the account under its label (placed exactly on its glyphs). Page 2 is
    # a scan printing it again with no label (no rule finds it), which the first OCR read
    # garbles: the value is already placed, so that print got no box. The re-read of the
    # SAVED file reads it exactly -- and burns it.
    labelled = f"बैंक खाता नं. {ACCOUNT} रहेको"
    bare = f"कमल कमल {ACCOUNT} रहेको"
    scan, scan_loc = _scan_of([bare, PLAIN_LINE])
    doc = _pages(_vector_page_doc([labelled, PLAIN_LINE]), fitz.open("pdf", scan))
    src = tmp_path / "two.pdf"
    doc.save(src)
    garbled = Locator(
        scan_loc.text.replace(ACCOUNT, ACCOUNT[:4] + "९" + ACCOUNT[5:]),
        scan_loc.rects,
        ocr=True,
    )

    def read(page, calls):
        return garbled if calls == 1 else _read_what_is_visible(page, scan_loc)

    stub_ocr(read)
    out = tmp_path / "out.pdf"

    report = _redact(src, out, transcript=f"{labelled}\n")

    assert report.unplaced == []
    start = scan_loc.text.index(ACCOUNT)
    box = fitz.Rect(scan_loc.rects[start])
    for r in scan_loc.rects[start : start + len(ACCOUNT)]:
        box |= r
    assert _black_share(out, box, 1) > 0.9


def test_the_residue_read_looks_for_each_member_of_a_list_too():
    loc = _lines("राहदानी नं. १२३४५६७ बुझेको")
    guided = [("PASSPORT-NO", "१२३४५६७, २३४५६७८९")]
    spans = pdf_module._guided_residue(loc, guided)
    assert [loc.text[s:e] for s, e in spans] == ["१२३४५६७"]


def test_a_value_exposed_by_removing_the_one_before_it_is_removed_too(tmp_path):
    # `ना.प्र.नं. ११११११,` ⏎ `२२२२२२`: the rules see the first number only; once it is
    # gone the second sits right after the label, and verification read it on the output
    # and refused the document (special.076-cr-0222, JAW-167). The page is read again.
    from tests.test_privacy_pdf_ocr import _vector_page_doc

    src = tmp_path / "in.pdf"
    out = tmp_path / "out.pdf"
    _vector_page_doc(["ना.प्र.नं. ११११११,", "२२२२२२ बुझेको"]).save(src)

    report = redact_pdf(src, out, mode=RedactionMode.STRICT)

    assert report.values_removed == 2
    assert [s["surface"] for s in report.span_shapes] == ["page", "page_exposed"]
    with fitz.open(out) as doc:
        text = doc[0].get_text()
    assert "११११११" not in text and "२२२२२२" not in text
