"""``redact_pdf(..., unplaced_fallback=...)`` and scans whose text layer survives stripping.

Tesseract is stubbed as in ``test_privacy_pdf_ocr``: the "OCR" is a locator built from the
glyph map of the vector page a scan was rendered from, minus whatever is now under black.
All values are synthetic.
"""

# ruff: noqa: F811 - pytest injects the imported `stub_ocr` fixture by parameter name

from __future__ import annotations

import fitz
import pytest

from likhit.privacy import RedactionMode, redact_pdf
from likhit.privacy import pdf as pdf_module
from likhit.privacy import pdf_ocr
from likhit.privacy.pdf_ocr import Locator, partially_shows, relocate_value
from tests.test_privacy_pdf_ocr import (
    PLAIN_LINE,
    _black_share,
    _pages,
    _read_what_is_visible,
    _scan_of,
    _vector_page_doc,
)
from tests.test_privacy_pdf_ocr import stub_ocr  # noqa: F401 - the fixture

# Synthetic: a citizenship number as the transcript (a better OCR) has it, under its label.
CIT = "१२-३४-५६-७८९०१"
CIT_LINE = f"ना.प्र.नं. {CIT} बुझेको"
# What Tesseract made of that line: the label read as Latin capitals (the rules miss it),
# ASCII digits, and the last-but-one digit misread -- no exact match anywhere.
GARBLED = "12-34-56-78981"
GARBLED_LINE = f"ALIA, {GARBLED} बुझेको"
# Only the first six digits survive: too far for a line match, enough to name the page.
PARTIAL_LINE = "ALIA, 12-34-56-00000 बुझेको"
TRANSCRIPT = f"{PLAIN_LINE}\n{CIT_LINE}\n"


def _scan_read_as(lines: list[str], read_as: list[str]):
    """A scan showing ``lines`` whose stub OCR reads ``read_as`` instead (same lines)."""

    data, _shown = _scan_of(lines)
    text, rects = pdf_module.page_glyph_map(_vector_page_doc(read_as)[0])
    return data, Locator(text, rects, ocr=True)


def _line_rect(loc: Locator, line: int) -> fitz.Rect:
    """The ink of the ``line``-th line (0-based) of ``loc``."""

    start = 0
    for _ in range(line):
        start = loc.text.index("\n", start) + 1
    end = loc.text.find("\n", start)
    rects = [r for r in loc.rects[start:end] if r is not None]
    out = fitz.Rect(rects[0])
    for r in rects[1:]:
        out |= r
    return out


def _redact(src, out, **kwargs):
    return redact_pdf(src, out, mode=RedactionMode.STRICT, ocr=True, **kwargs)


# ------------------------------------------------------------------- fuzzy re-location
def _loc(text: str) -> Locator:
    return Locator(
        text, [fitz.Rect(i, 0, i + 1, 1) for i in range(len(text))], ocr=True
    )


def test_relocate_matches_devanagari_against_ascii_with_one_misread_digit():
    loc = _loc(f"कमल कमल ALIA, {GARBLED} बुझेको")
    assert pdf_ocr.locate_value(loc, CIT, approximate=False) == []
    (span,) = relocate_value(loc, CIT)
    assert loc.text[span[0] : span[1]] == GARBLED


def test_relocate_matches_spaced_digits_and_digit_lookalike_letters():
    spaced = "1 2 3 4 5 6 7 8 9 0 1"
    assert relocate_value(_loc(f"ना.प्र.नं. {spaced}"), "१२३४५६७८९०१")
    # `l` read for 1 and `O` for 0.
    assert relocate_value(_loc("ना.प्र.नं. l2345678 9O1"), "१२३४५६७८९०१")


def test_relocate_skips_another_required_values_exact_print():
    # A different required value one digit away is printed; it is that value, not a
    # garbled copy of this one.
    other = "12345678902"
    loc = _loc(f"ना.प्र.नं. {other}")
    assert relocate_value(loc, "12345678901")
    assert relocate_value(loc, "12345678901", exclude=frozenset({other})) == []


def test_partially_shows_needs_half_a_long_value_in_one_written_number():
    assert partially_shows(_loc(PARTIAL_LINE), CIT)
    # Six shared digits split over two numbers are not one written number.
    assert not partially_shows(_loc("123 ... 456 रकम"), CIT)
    assert not partially_shows(_loc(PLAIN_LINE), CIT)
    assert partially_shows(_loc("mail: anita.k@exampel.com"), "anita.k@example.com")
    assert not partially_shows(_loc("mail: ram@example.com"), "anita.k@example.com")


# ------------------------------------------------------------------------- line blackout
def test_an_unplaced_value_is_held_without_the_fallback(tmp_path, stub_ocr):
    data, loc = _scan_read_as([PLAIN_LINE, CIT_LINE], [PLAIN_LINE, GARBLED_LINE])
    src = tmp_path / "scan.pdf"
    src.write_bytes(data)
    stub_ocr(loc)
    with pytest.raises(ValueError, match="could not be placed"):
        _redact(src, tmp_path / "out.pdf", transcript=TRANSCRIPT)


def test_line_fallback_blacks_out_the_whole_line_of_a_fuzzy_ocr_match(
    tmp_path, stub_ocr
):
    data, loc = _scan_read_as([PLAIN_LINE, CIT_LINE], [PLAIN_LINE, GARBLED_LINE])
    src = tmp_path / "scan.pdf"
    src.write_bytes(data)
    stub_ocr(loc)
    out = tmp_path / "out.pdf"

    report = _redact(src, out, transcript=TRANSCRIPT, unplaced_fallback="line")

    assert report.unplaced == []
    assert report.fallback_lines == [
        {
            "page": None,
            "kind": report.fallback_lines[0]["kind"],
            "shape": "##-##-##-#####",
        }
    ]
    assert CIT not in repr(report.as_dict()) and GARBLED not in repr(report.as_dict())
    line = _line_rect(loc, 1)
    # The whole line -- label and the word after the value too -- not just the digits.
    assert _black_share(out, line) > 0.9
    with fitz.open(out) as doc:
        width = doc[0].rect.width
        assert doc[0].get_text().strip() == ""
    assert _black_share(out, fitz.Rect(2, line.y0, 20, line.y1)) > 0.9, "not full width"
    assert _black_share(out, _line_rect(loc, 0)) < 0.5
    assert line.x1 < width


def test_line_fallback_on_a_vector_page_drops_its_text_layer(tmp_path, stub_ocr):
    # A Unicode page whose glyph layer garbles the value (a broken ToUnicode map).
    doc = _vector_page_doc([PLAIN_LINE, GARBLED_LINE])
    text, rects = pdf_module.page_glyph_map(doc[0])
    src = tmp_path / "vector.pdf"
    doc.save(src)
    stub_ocr(Locator(text, rects, ocr=True))
    out = tmp_path / "out.pdf"

    report = _redact(src, out, transcript=TRANSCRIPT, unplaced_fallback="line")

    assert report.unplaced == [] and len(report.fallback_lines) == 1
    # The page had nothing else removed: the fallback's change is what counts it.
    assert report.pages_changed == 1
    with fitz.open(out) as res:
        assert pdf_module.page_glyph_map(res[0])[0].strip() == ""
    glyphs = Locator(text, rects, ocr=False)
    assert _black_share(out, _line_rect(glyphs, 1)) > 0.9
    assert _black_share(out, _line_rect(glyphs, 0)) < 0.5


def test_a_vector_page_is_read_by_ocr_when_its_glyph_map_misses_the_value(
    tmp_path, stub_ocr
):
    # A broken ToUnicode map: the text layer has no digits there, the picture does.
    doc = _vector_page_doc([PLAIN_LINE, "ALIA, कमल कमल बुझेको"])
    src = tmp_path / "vector.pdf"
    doc.save(src)
    seen = _vector_page_doc([PLAIN_LINE, GARBLED_LINE])
    text, rects = pdf_module.page_glyph_map(seen[0])
    stub_ocr(Locator(text, rects, ocr=True))
    out = tmp_path / "out.pdf"

    report = _redact(src, out, transcript=TRANSCRIPT, unplaced_fallback="line")

    assert report.unplaced == [] and len(report.fallback_lines) == 1
    with fitz.open(out) as res:
        assert pdf_module.page_glyph_map(res[0])[0].strip() == ""
    assert _black_share(out, _line_rect(Locator(text, rects, ocr=True), 1)) > 0.9


def test_line_fallback_alone_still_holds_a_value_no_line_matches(tmp_path, stub_ocr):
    data, loc = _scan_read_as([PLAIN_LINE, CIT_LINE], [PLAIN_LINE, PARTIAL_LINE])
    src = tmp_path / "scan.pdf"
    src.write_bytes(data)
    stub_ocr(loc)
    dry = _redact(
        src, None, dry_run=True, transcript=TRANSCRIPT, unplaced_fallback="line"
    )
    assert [(u["page"], u["fallback"]) for u in dry.unplaced] == [
        (None, "no line matches")
    ]
    with pytest.raises(ValueError, match="could not be placed"):
        _redact(
            src, tmp_path / "out.pdf", transcript=TRANSCRIPT, unplaced_fallback="line"
        )


EXACT_LINE = "ALIA, 12-34-56-78901 बुझेको"


def test_an_exact_print_already_credited_is_not_credited_again(tmp_path, stub_ocr):
    # The transcript has the value twice. The page prints it once readably (credited by
    # placement) and once too garbled for any line match: the fallback must not count the
    # readable print a second time and publish the garbled copy.
    data, loc = _scan_read_as(
        [CIT_LINE, PLAIN_LINE, CIT_LINE], [EXACT_LINE, PLAIN_LINE, PARTIAL_LINE]
    )
    src = tmp_path / "scan.pdf"
    src.write_bytes(data)
    stub_ocr(loc)
    twice = f"{CIT_LINE}\n{PLAIN_LINE}\n{CIT_LINE}\n"
    dry = _redact(src, None, dry_run=True, transcript=twice, unplaced_fallback="line")
    assert dry.guided_placed == 1
    assert [u["fallback"] for u in dry.unplaced] == ["no creditable line match"]
    assert dry.fallback_lines == []


def test_a_garbled_copy_beside_an_exact_print_is_still_found(tmp_path, stub_ocr):
    data, loc = _scan_read_as(
        [CIT_LINE, PLAIN_LINE, CIT_LINE], [EXACT_LINE, PLAIN_LINE, GARBLED_LINE]
    )
    src = tmp_path / "scan.pdf"
    src.write_bytes(data)
    stub_ocr(loc)
    out = tmp_path / "out.pdf"
    twice = f"{CIT_LINE}\n{PLAIN_LINE}\n{CIT_LINE}\n"

    report = _redact(src, out, transcript=twice, unplaced_fallback="line")

    assert report.guided_placed == 1 and len(report.fallback_lines) == 1
    assert _black_share(out, _line_rect(loc, 2)) > 0.9
    assert _black_share(out, _line_rect(loc, 1)) < 0.5


def test_relocate_needs_a_whole_address_and_skips_a_quoted_other_one():
    # The local part alone is a word in prose, not an address.
    assert relocate_value(_loc("anita attended the hearing"), "anita@example.com") == []
    # One OCR error in a whole address is still found.
    assert relocate_value(_loc("mail: anita@exampie.com"), "anita@example.com")
    # Another required address, quoted on the page, is still that other address.
    quoted = _loc('mail: "anita@verylongexamplf.com"')
    other = frozenset({"anita@verylongexamplf.com"})
    assert relocate_value(quoted, "anita@verylongexample.com", exclude=other) == []


def test_relocate_never_joins_two_fields_across_a_word():
    assert relocate_value(_loc("ना.प्र.नं. 12345 बीच 678901"), "12345678901") == []
    assert relocate_value(_loc("ना.प्र.नं. 12345-678901"), "12345678901")


def test_a_print_placed_exactly_for_one_value_never_credits_another(tmp_path, stub_ocr):
    # The first read shows `…03` exactly (placing that value); the second read of the
    # SAME print says `…02`, one edit from the missing `…01`. One print, one value.
    data, read03 = _scan_read_as([CIT_LINE], ["ALIA, 12-34-56-78903 बुझेको"])
    _, read02 = _scan_read_as([CIT_LINE], ["ALIA, 12-34-56-78902 बुझेको"])
    src = tmp_path / "scan.pdf"
    src.write_bytes(data)
    stub_ocr(lambda page, n: _read_what_is_visible(page, read02 if n == 2 else read03))
    both = f"{CIT_LINE}\nना.प्र.नं. १२-३४-५६-७८९०३ बुझेको\n"
    dry = _redact(src, None, dry_run=True, transcript=both, unplaced_fallback="line")
    assert dry.guided_placed == 1 and dry.fallback_lines == []
    assert [u["fallback"] for u in dry.unplaced] == ["no creditable line match"]


def test_a_placed_print_does_not_name_the_page_of_a_missing_copy(tmp_path, stub_ocr):
    # The value is needed twice; page 1 prints it once (placed), page 2 shows nothing
    # like it. Withholding page 1 would publish wherever the second copy really is.
    scan, loc = _scan_read_as([CIT_LINE], [EXACT_LINE])
    plain = _vector_page_doc([PLAIN_LINE])
    src = tmp_path / "two.pdf"
    _pages(fitz.open("pdf", scan), plain).save(src)
    vtext, vrects = pdf_module.page_glyph_map(plain[0])
    vloc = Locator(vtext, vrects, ocr=True)
    stub_ocr(
        lambda page, _n: _read_what_is_visible(page, loc if page.number == 0 else vloc)
    )
    twice = f"{CIT_LINE}\n{CIT_LINE}\n"
    dry = _redact(src, None, dry_run=True, transcript=twice, unplaced_fallback="page")
    assert dry.withheld_pages == []
    assert [u["fallback"] for u in dry.unplaced] == ["no page shows part of it"]


def test_a_band_clipped_off_the_page_is_empty():
    doc = fitz.open()
    page = doc.new_page()
    assert pdf_module._line_band(page, [fitz.Rect(10, 900, 50, 910)]).is_empty


def test_relocate_never_takes_another_required_address():
    loc = _loc("mail: anita.k@example.com")
    assert relocate_value(loc, "anita.x@example.com")
    assert (
        relocate_value(
            loc, "anita.x@example.com", exclude=frozenset({"anita.k@example.com"})
        )
        == []
    )


def test_one_print_near_two_required_values_credits_only_one(tmp_path, stub_ocr):
    # `12-34-56-78902` is one edit from both required values: it is ONE print, so it
    # places one of them; the other holds the document.
    near = "ALIA, 12-34-56-78902 बुझेको"
    data, loc = _scan_read_as([CIT_LINE], [near])
    src = tmp_path / "scan.pdf"
    src.write_bytes(data)
    stub_ocr(loc)
    both = f"{CIT_LINE}\nना.प्र.नं. १२-३४-५६-७८९०३ बुझेको\n"
    dry = _redact(src, None, dry_run=True, transcript=both, unplaced_fallback="line")
    assert len(dry.fallback_lines) == 1
    assert [u["fallback"] for u in dry.unplaced] == ["no creditable line match"]


def test_two_close_lines_are_two_occurrences(tmp_path, stub_ocr):
    # Garbled copies on adjacent lines: their padded bands overlap, their prints do not.
    data, loc = _scan_read_as([CIT_LINE, CIT_LINE], [GARBLED_LINE, GARBLED_LINE])
    src = tmp_path / "scan.pdf"
    src.write_bytes(data)
    stub_ocr(loc)
    twice = f"{CIT_LINE}\n{CIT_LINE}\n"
    report = _redact(
        src, tmp_path / "out.pdf", transcript=twice, unplaced_fallback="line"
    )
    assert len(report.fallback_lines) == 2 and report.unplaced == []


# ---------------------------------------------------------------- page placeholder
def test_page_fallback_withholds_the_page_that_shows_part_of_the_value(
    tmp_path, stub_ocr
):
    scan, loc = _scan_read_as([CIT_LINE], [PARTIAL_LINE])
    plain = _vector_page_doc([PLAIN_LINE])
    src = tmp_path / "two.pdf"
    _pages(fitz.open("pdf", scan), plain).save(src)
    vtext, vrects = pdf_module.page_glyph_map(plain[0])
    vloc = Locator(vtext, vrects, ocr=True)
    stub_ocr(
        lambda page, _n: _read_what_is_visible(page, loc if page.number == 0 else vloc)
    )
    out = tmp_path / "out.pdf"

    report = _redact(src, out, transcript=TRANSCRIPT, unplaced_fallback="page")

    assert report.unplaced == [] and report.withheld_pages == [1]
    with fitz.open(out) as doc:
        assert pdf_module.page_glyph_map(doc[0])[0].strip() == ""
        assert doc[0].get_links() == [] and not list(doc[0].annots())
        # Page 2 is untouched text.
        assert "बुझेको" in doc[1].get_text()
    # The value's place now shows the placeholder's white, not the scan's ink.
    assert _black_share(out, _line_rect(loc, 0)) < 0.05


def test_page_association_reads_every_source_before_clearing(tmp_path, stub_ocr):
    # Two missing copies: one partly on a scan, one partly in the PIXELS of a vector page
    # whose text layer has no digits there. Both pages must be withheld.
    scan, loc = _scan_read_as([CIT_LINE], [PARTIAL_LINE])
    vector = _vector_page_doc([PLAIN_LINE, "ALIA, कमल कमल बुझेको"])
    src = tmp_path / "two.pdf"
    _pages(fitz.open("pdf", scan), vector, _vector_page_doc([PLAIN_LINE])).save(src)
    vtext, vrects = pdf_module.page_glyph_map(
        _vector_page_doc([PLAIN_LINE, PARTIAL_LINE])[0]
    )
    ptext, prects = pdf_module.page_glyph_map(_vector_page_doc([PLAIN_LINE])[0])
    reads = {
        0: loc,
        1: Locator(vtext, vrects, ocr=True),
        2: Locator(ptext, prects, ocr=True),
    }
    stub_ocr(lambda page, _n: _read_what_is_visible(page, reads[page.number]))
    twice = f"{CIT_LINE}\n{CIT_LINE}\n"
    dry = _redact(src, None, dry_run=True, transcript=twice, unplaced_fallback="page")
    assert dry.withheld_pages == [1, 2] and dry.unplaced == []


def test_page_fallback_on_an_anchored_page_withholds_that_page(tmp_path, stub_ocr):
    data, loc = _scan_read_as([PLAIN_LINE], [PLAIN_LINE])
    src = tmp_path / "two.pdf"
    _pages(fitz.open("pdf", data), _vector_page_doc([PLAIN_LINE])).save(src)
    stub_ocr(loc)
    report = _redact(
        src,
        tmp_path / "out.pdf",
        transcript={1: f"{CIT_LINE}\n"},
        unplaced_fallback="page",
    )
    assert report.withheld_pages == [1] and report.unplaced == []


def test_page_fallback_still_holds_a_value_no_page_shows_any_part_of(
    tmp_path, stub_ocr
):
    # page=None and nothing on any page resembles the value: which page would we withhold?
    data, loc = _scan_read_as([PLAIN_LINE], [PLAIN_LINE])
    src = tmp_path / "two.pdf"
    _pages(fitz.open("pdf", data), _vector_page_doc([PLAIN_LINE])).save(src)
    stub_ocr(loc)
    dry = _redact(
        src, None, dry_run=True, transcript=TRANSCRIPT, unplaced_fallback="page"
    )
    assert [(u["page"], u["fallback"]) for u in dry.unplaced] == [
        (None, "no page shows part of it")
    ]
    assert dry.withheld_pages == []
    with pytest.raises(ValueError, match="could not be placed"):
        _redact(
            src, tmp_path / "out.pdf", transcript=TRANSCRIPT, unplaced_fallback="page"
        )
    assert not (tmp_path / "out.pdf").exists()


def test_page_fallback_never_withholds_every_page(tmp_path, stub_ocr):
    data, loc = _scan_read_as([CIT_LINE], [PARTIAL_LINE])
    src = tmp_path / "one.pdf"
    src.write_bytes(data)
    stub_ocr(loc)
    dry = _redact(
        src, None, dry_run=True, transcript=TRANSCRIPT, unplaced_fallback="page"
    )
    assert [u["fallback"] for u in dry.unplaced] == ["every page would be withheld"]
    with pytest.raises(ValueError, match="could not be placed"):
        _redact(
            src, tmp_path / "out.pdf", transcript=TRANSCRIPT, unplaced_fallback="page"
        )


def test_a_blank_pages_values_still_hold_under_the_page_fallback(tmp_path, stub_ocr):
    doc = _vector_page_doc([PLAIN_LINE])
    doc.new_page()
    src = tmp_path / "blank.pdf"
    doc.save(src)
    text, rects = pdf_module.page_glyph_map(doc[0])
    stub_ocr(Locator(text, rects, ocr=True))
    with pytest.raises(ValueError, match="could not be placed"):
        _redact(
            src,
            tmp_path / "out.pdf",
            transcript={2: f"{CIT_LINE}\n"},
            unplaced_fallback="page",
        )


def test_the_residue_check_still_refuses_under_the_fallback(tmp_path, stub_ocr):
    # The OCR keeps reading a labelled mobile number however the page is burned: the
    # fallback must not get a document past the post-save check.
    data, loc = _scan_read_as([PLAIN_LINE, CIT_LINE], [PLAIN_LINE, GARBLED_LINE])
    src = tmp_path / "scan.pdf"
    src.write_bytes(data)
    extra = "\nमोबाइल नं. ९८५१२३४५६७"
    somewhere = fitz.Rect(72, 300, 80, 310)
    stubborn = Locator(
        loc.text + extra, list(loc.rects) + [somewhere] * len(extra), ocr=True
    )
    stub_ocr(lambda _page, _n: stubborn)
    with pytest.raises(ValueError, match="verification failed"):
        _redact(
            src, tmp_path / "out.pdf", transcript=TRANSCRIPT, unplaced_fallback="page"
        )
    assert not (tmp_path / "out.pdf").exists()


def test_the_option_is_validated(tmp_path):
    src = tmp_path / "x.pdf"
    _vector_page_doc([PLAIN_LINE]).save(src)
    with pytest.raises(ValueError, match="one of"):
        redact_pdf(src, tmp_path / "o.pdf", ocr=True, unplaced_fallback="pages")
    with pytest.raises(ValueError, match="needs ocr=True"):
        redact_pdf(src, tmp_path / "o.pdf", unplaced_fallback="line")


# ------------------------------------------------ a raster page whose text layer survives
def _edge_glyph(page: fitz.Page) -> None:
    """A glyph straddling the left page edge: a whole-page redaction keeps it."""

    page.insert_text((-12, 300), "W9", fontname="helv", fontsize=14)


def test_a_flattened_page_keeps_no_glyph_that_straddles_its_edge(tmp_path, stub_ocr):
    # Preeti keystrokes (a legacy font page, flattened) plus one glyph over the edge:
    # main refused this document ("redacted as an image but still carries a text layer").
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 90), ";Dks{ g+= (*%!@#$%^&", fontname="helv", fontsize=14)
    _edge_glyph(page)
    src = tmp_path / "legacy.pdf"
    doc.save(src)
    with fitz.open(src) as d:
        assert "W" in pdf_module.page_glyph_map(d[0])[0]
    text, rects = pdf_module.page_glyph_map(_vector_page_doc([PLAIN_LINE])[0])
    stub_ocr(Locator(text, rects, ocr=True))

    report = _redact(src, tmp_path / "out.pdf")

    assert report.pages_by_path["flatten"] == 1
    with fitz.open(tmp_path / "out.pdf") as out:
        assert pdf_module.page_glyph_map(out[0])[0].strip() == ""


def test_a_scan_whose_text_layer_survives_stripping_is_rasterised(tmp_path, stub_ocr):
    data, loc = _scan_of([PLAIN_LINE], junk_layer="junk")
    scan = fitz.open("pdf", data)
    _edge_glyph(scan[0])
    src = tmp_path / "scan.pdf"
    scan.save(src)
    stub_ocr(loc)
    out = tmp_path / "out.pdf"

    report = _redact(src, out)

    assert report.text_layer_rasterised_pages == [1]
    with fitz.open(out) as doc:
        assert pdf_module.page_glyph_map(doc[0])[0].strip() == ""
    # The scan's ink is still there.
    assert _black_share(out, _line_rect(loc, 0)) > 0.02


# ------------------------------------- a value only the text layer carries: rasterise all
# The value in ASCII, as a text layer may carry it where the page shows nothing.
HIDDEN = "ID 12-34-56-78901"
# A legacy-font (Preeti keystroke) line: the page is flattened and read by OCR only.
PREETI_LINE = ";Dks{ g+= (*%!@#$%^&"


def _plain_read() -> Locator:
    text, rects = pdf_module.page_glyph_map(_vector_page_doc([PLAIN_LINE])[0])
    return Locator(text, rects, ocr=True)


def _legacy_doc(**value_style) -> fitz.Document:
    """A legacy-font page (flattened, OCR reads only PLAIN_LINE) whose text layer also
    carries :data:`HIDDEN` drawn with ``value_style``, then a Unicode text page."""

    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 90), PREETI_LINE, fontname="helv", fontsize=14)
    page.insert_text((72, 300), HIDDEN, fontname="helv", fontsize=9, **value_style)
    return _pages(doc, _vector_page_doc([PLAIN_LINE]))


def _save_legacy(tmp_path, stub_ocr, **value_style):
    src = tmp_path / "legacy.pdf"
    _legacy_doc(**value_style).save(src)
    stub_ocr(_plain_read())
    return src


WHITE = {"color": (1, 1, 1)}


@pytest.mark.parametrize("level", ["line", "page"])
def test_a_value_only_the_text_layer_carries_rasterises_every_page(
    tmp_path, stub_ocr, level
):
    src = _save_legacy(tmp_path, stub_ocr, **WHITE)
    out = tmp_path / "out.pdf"

    report = _redact(src, out, transcript=TRANSCRIPT, unplaced_fallback=level)

    assert report.unplaced == [] and report.withheld_pages == []
    assert [(u["page"], u["fallback"]) for u in report.text_layer_dropped] == [
        (None, pdf_module.RASTERISED_ALL)
    ]
    # Page 2 was text; page 1 was already flattened.
    assert report.pages_by_path["flatten"] == 1
    assert report.rasterised_all_pages == [2]
    assert report.as_dict()["text_layer_dropped"] == report.text_layer_dropped
    with fitz.open(out) as doc:
        for page in doc:
            assert pdf_module.page_glyph_map(page)[0].strip() == ""
            assert page.get_text().strip() == ""
    # Page 2 still shows its text, as a picture.
    assert _black_share(out, fitz.Rect(72, 76, 200, 94), page_no=1) > 0.02


def test_invisible_render_mode_text_counts_as_invisible(tmp_path, stub_ocr):
    src = _save_legacy(tmp_path, stub_ocr, render_mode=3)
    report = _redact(
        src, tmp_path / "out.pdf", transcript=TRANSCRIPT, unplaced_fallback="page"
    )
    assert report.unplaced == [] and len(report.text_layer_dropped) == 1


def test_without_the_fallback_a_text_layer_only_value_still_holds(tmp_path, stub_ocr):
    src = _save_legacy(tmp_path, stub_ocr, **WHITE)
    with pytest.raises(ValueError, match="could not be placed"):
        _redact(src, tmp_path / "out.pdf", transcript=TRANSCRIPT)


@pytest.mark.parametrize("gray", [0.0, 0.7, 0.9])
def test_a_visible_text_layer_print_no_read_shows_still_holds(tmp_path, stub_ocr, gray):
    # The page PRINTS the value (black, or a light gray a reader still makes out), but
    # OCR reads nothing like it: rasterising would publish it.
    src = _save_legacy(tmp_path, stub_ocr, color=(gray, gray, gray))
    dry = _redact(
        src, None, dry_run=True, transcript=TRANSCRIPT, unplaced_fallback="page"
    )
    assert [u["fallback"] for u in dry.unplaced] == ["text layer prints it over ink"]
    assert dry.rasterised_all_pages == [] and dry.text_layer_dropped == []
    with pytest.raises(ValueError, match="could not be placed"):
        _redact(
            src, tmp_path / "o.pdf", transcript=TRANSCRIPT, unplaced_fallback="line"
        )


@pytest.mark.parametrize("at", [(72, 118), (72, 300)])
def test_a_scans_text_layer_never_clears_a_value(tmp_path, stub_ocr, at):
    # The scan prints the value at y=118 and our OCR misses it. Its invisible OCR layer
    # carries it either over the print or displaced onto blank paper: a scan's text layer
    # was read FROM the picture, so it is no evidence the picture lacks the value.
    data, loc = _scan_read_as([PLAIN_LINE, CIT_LINE], [PLAIN_LINE, PLAIN_LINE])
    scan = fitz.open("pdf", data)
    scan[0].insert_text(at, HIDDEN, fontname="helv", fontsize=9, render_mode=3)
    src = tmp_path / "scan.pdf"
    scan.save(src)
    stub_ocr(loc)
    dry = _redact(
        src, None, dry_run=True, transcript=TRANSCRIPT, unplaced_fallback="page"
    )
    assert [u["fallback"] for u in dry.unplaced] == ["text layer of a scanned page"]
    assert dry.rasterised_all_pages == [] and dry.text_layer_dropped == []


def test_an_unread_scan_elsewhere_keeps_a_text_layer_only_value_held(
    tmp_path, stub_ocr
):
    # Page 1 carries the value in white text; page 3, a scan, PRINTS it and our OCR
    # misses it there. No-ink on page 1 proves nothing about page 3's picture.
    legacy = _legacy_doc(**WHITE)
    data, scan_loc = _scan_read_as([PLAIN_LINE, CIT_LINE], [PLAIN_LINE, PLAIN_LINE])
    src = tmp_path / "three.pdf"
    _pages(legacy, fitz.open("pdf", data)).save(src)
    plain = _plain_read()
    stub_ocr(
        lambda page, _n: _read_what_is_visible(
            page, scan_loc if page.number == 2 else plain
        )
    )
    dry = _redact(
        src, None, dry_run=True, transcript=TRANSCRIPT, unplaced_fallback="page"
    )
    assert [u["fallback"] for u in dry.unplaced] == ["a page image may show it"]
    assert dry.rasterised_all_pages == [] and dry.text_layer_dropped == []


def test_vector_artwork_keeps_a_text_layer_only_value_held(tmp_path, stub_ocr):
    # Digits drawn as outlines are paths, not glyphs: OCR missing them proves nothing.
    doc = _legacy_doc(**WHITE)
    doc[1].draw_line(fitz.Point(72, 400), fitz.Point(200, 400))
    src = tmp_path / "drawn.pdf"
    doc.save(src)
    stub_ocr(_plain_read())
    dry = _redact(
        src, None, dry_run=True, transcript=TRANSCRIPT, unplaced_fallback="page"
    )
    assert [u["fallback"] for u in dry.unplaced] == ["a page drawing may show it"]
    assert dry.text_layer_dropped == []


def test_another_held_value_means_nothing_is_rasterised(tmp_path, stub_ocr):
    # One value only the text layer carries; another no page shows at all holds the
    # document anyway, so rasterising would buy nothing.
    src = _save_legacy(tmp_path, stub_ocr, **WHITE)
    both = f"{TRANSCRIPT}सम्पर्क नं. ९८०९९८८७७६\n"
    dry = _redact(src, None, dry_run=True, transcript=both, unplaced_fallback="page")
    assert [u["fallback"] for u in dry.unplaced] == ["no page shows part of it"] * 2
    assert dry.rasterised_all_pages == [] and dry.text_layer_dropped == []


def test_the_residue_check_still_gates_a_rasterised_document(tmp_path, stub_ocr):
    src = _save_legacy(tmp_path, stub_ocr, **WHITE)
    loc = _plain_read()
    # A mobile sharing no run of digits with the hidden value (or it names the page).
    extra = "\nमोबाइल नं. ९८०९९८८७७६"
    somewhere = fitz.Rect(72, 400, 80, 410)
    stubborn = Locator(
        loc.text + extra, list(loc.rects) + [somewhere] * len(extra), ocr=True
    )
    stub_ocr(lambda _page, _n: stubborn)
    with pytest.raises(ValueError, match="verification failed"):
        _redact(
            src, tmp_path / "out.pdf", transcript=TRANSCRIPT, unplaced_fallback="page"
        )
    assert not (tmp_path / "out.pdf").exists()
