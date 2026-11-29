"""Legacy-font (Preeti) pages: transcript values located on the decoded glyphs.

A Word file typed in Preeti and printed to PDF without the face installed draws Preeti's
KEYSTROKES in a fallback Latin font: a mobile number ``९८५१२३४५६७`` is printed as
``(*%!@#$%^&``. OCR of that page reads punctuation, never the number, so the transcript's
value used to stay unplaced and the document was held. ``redact_pdf`` now decodes the
page's legacy glyphs in place with likhit's own legacy maps (by font name, or by content)
and places the value on the glyphs that print it.

Synthetic values only (the repo is public).
"""

from __future__ import annotations

import fitz
import pytest

from likhit.privacy import RedactionMode, redact_pdf
from likhit.privacy import pdf as pdf_module
from likhit.privacy import pdf_ocr
from likhit.privacy.pdf_ocr import Locator, place_guided_values

from tests.synthetic_pdfs import _PREETI_LINES, _rename_base_fonts

# Unicode -> Preeti keystroke for each Devanagari digit (Preeti's shifted number row).
_TO_PREETI_DIGITS = str.maketrans("१२३४५६७८९०", "!@#$%^&*()")

MOBILE = "९८५१२३४५६७"
MOBILE_PREETI = MOBILE.translate(_TO_PREETI_DIGITS)  # "(*%!@#$%^&"
# What a reader would read in a transcript of the page (Unicode), labelled.
TRANSCRIPT = f"सम्पर्क नं. {MOBILE}\n"


def _preeti_page(
    value_line: str, *, font_name: str = "ABCDEF+Times", **text_kwargs
) -> fitz.Document:
    """A page of Preeti keystrokes in a Latin font (renamed: only content says legacy)."""

    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    y = 100.0
    for line in _PREETI_LINES * 3:
        page.insert_text((60, y), line, fontname="helv", fontsize=11)
        y += 18
    page.insert_text(
        (60, y + 18), value_line, fontname="helv", fontsize=11, **text_kwargs
    )
    _rename_base_fonts(doc, font_name)
    return doc


def _blind_ocr(page, **_kwargs) -> Locator:
    """What Tesseract makes of a Preeti page: the keystrokes, as Latin punctuation."""

    text, rects = pdf_module.page_glyph_map(page)
    return Locator(text, rects, ocr=True)


@pytest.fixture
def blind_ocr(monkeypatch):
    monkeypatch.setattr(pdf_ocr, "ocr_char_locator", _blind_ocr)
    monkeypatch.setattr(pdf_ocr, "tesseract_available", lambda _lang="nep": True)


def _keystroke_rect(page: fitz.Page, keystrokes: str) -> fitz.Rect:
    text, rects = pdf_module.page_glyph_map(page)
    start = text.index(keystrokes)
    box = fitz.Rect(rects[start])
    for rect in rects[start : start + len(keystrokes)]:
        box |= rect
    return box


def _black_share(path, rect: fitz.Rect) -> float:
    with fitz.open(path) as doc:
        pix = doc[0].get_pixmap(dpi=72, colorspace=fitz.csGRAY, clip=rect)
        return sum(1 for b in pix.samples if b < 60) / max(len(pix.samples), 1)


# ------------------------------------------------------------------ the decoded glyph map
def test_content_detected_preeti_font_is_decoded_in_place_digit_for_glyph():
    doc = _preeti_page(f"df]afO{{n g+= {MOBILE_PREETI}")
    decoders = pdf_module.legacy_font_decoders(doc)
    assert decoders, "likhit's content detection should call the face Preeti-encoded"

    text, rects = pdf_module.legacy_glyph_map(doc[0], decoders)

    assert MOBILE in text
    start = text.index(MOBILE)
    raw_text, raw_rects = pdf_module.page_glyph_map(doc[0])
    raw_start = raw_text.index(MOBILE_PREETI)
    # The k-th decoded digit carries the k-th keystroke glyph's box, exactly.
    for k in range(len(MOBILE)):
        assert rects[start + k] == raw_rects[raw_start + k]


def test_a_font_named_preeti_is_decoded_by_name():
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((60, 100), MOBILE_PREETI, fontname="helv", fontsize=11)
    _rename_base_fonts(doc, "BCDEFG+Preeti")

    decoders = pdf_module.legacy_font_decoders(doc)
    text, _rects = pdf_module.legacy_glyph_map(doc[0], decoders)

    assert MOBILE in text


def test_an_english_page_is_not_decoded():
    # The same punctuation in genuine English text: no legacy font, so nothing decodes.
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text(
        (60, 100), "Reference (*%!@#$%^&) of the committee report", fontname="helv"
    )
    decoders = pdf_module.legacy_font_decoders(doc)
    text, _rects = pdf_module.legacy_glyph_map(doc[0], decoders)

    assert decoders == {}
    assert MOBILE not in text


def test_invisible_legacy_glyphs_are_masked_out():
    doc = _preeti_page(MOBILE_PREETI, render_mode=3)
    decoders = pdf_module.legacy_font_decoders(doc)
    text, _rects = pdf_module.legacy_glyph_map(doc[0], decoders)

    assert MOBILE not in text
    assert pdf_module._UNSEEN_GLYPH * len(MOBILE) in text


def test_white_legacy_glyphs_are_masked_out():
    doc = _preeti_page(MOBILE_PREETI, color=(1, 1, 1))
    decoders = pdf_module.legacy_font_decoders(doc)
    text, _rects = pdf_module.legacy_glyph_map(doc[0], decoders)

    assert MOBILE not in text


def test_white_legacy_glyphs_on_a_dark_panel_are_visible_and_decoded():
    # White text on a dark box is ink a reader sees: the render decides, not the colour
    # (pr-agent on likhit#149).
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    y = 100.0
    for line in _PREETI_LINES * 3:
        page.insert_text((60, y), line, fontname="helv", fontsize=11)
        y += 18
    page.draw_rect(fitz.Rect(50, y + 2, 300, y + 24), color=(0, 0, 0), fill=(0, 0, 0))
    page.insert_text(
        (60, y + 18), MOBILE_PREETI, fontname="helv", fontsize=11, color=(1, 1, 1)
    )
    _rename_base_fonts(doc, "ABCDEF+Times")
    decoders = pdf_module.legacy_font_decoders(doc)

    text, _rects = pdf_module.legacy_glyph_map(doc[0], decoders)

    assert MOBILE in text


@pytest.mark.parametrize("cover", ["white box", "image"])
def test_legacy_glyphs_covered_by_a_later_drawing_are_masked_out(cover):
    # The span is black and opaque, but something drawn after it hides it: its colour
    # and alpha say "visible", the render does not.
    doc = _preeti_page(MOBILE_PREETI)
    page = doc[0]
    box = _keystroke_rect(page, MOBILE_PREETI)
    if cover == "white box":
        page.draw_rect(box, color=(1, 1, 1), fill=(1, 1, 1), overlay=True)
    else:
        pix = fitz.Pixmap(fitz.csGRAY, fitz.IRect(0, 0, 8, 8))
        pix.set_rect(pix.irect, (180,))
        page.insert_image(box, pixmap=pix, overlay=True)
    decoders = pdf_module.legacy_font_decoders(doc)

    text, _rects = pdf_module.legacy_glyph_map(page, decoders)

    assert MOBILE not in text
    # The rest of the page (visible) is still decoded.
    assert "नेपाल" in text or "न" in text


# -------------------------------------------------------------------------- placement credit
def test_a_shown_glyph_map_credits_placement_and_a_plain_one_does_not():
    loc = Locator(f"सम्पर्क नं. {MOBILE}\n", [fitz.Rect(0, 0, 5, 5)] * 22, ocr=False)
    ocr = Locator("blank\n", [fitz.Rect(0, 0, 5, 5)] * 6, ocr=True)
    values = [("PHONE-NO", MOBILE)]

    plain = place_guided_values(values, [ocr, loc])
    shown = place_guided_values(
        values, [ocr, Locator(loc.text, loc.rects, ocr=False, shown=True)]
    )

    assert plain.placed == 0 and plain.unplaced
    assert shown.placed == 1 and shown.unplaced == []


# ---------------------------------------------------------------------------- end to end
@pytest.mark.parametrize("anchored", [True, False])
def test_a_value_printed_in_preeti_keystrokes_is_placed_and_burned(
    tmp_path, blind_ocr, anchored
):
    doc = _preeti_page(f"df]afO{{n g+= {MOBILE_PREETI}")
    src = tmp_path / "preeti.pdf"
    doc.save(src)
    value_rect = _keystroke_rect(doc[0], MOBILE_PREETI)
    out = tmp_path / "out.pdf"

    report = redact_pdf(
        src,
        out,
        mode=RedactionMode.STRICT,
        ocr=True,
        transcript={1: TRANSCRIPT} if anchored else TRANSCRIPT,
    )

    assert report.pages_by_path["flatten"] == 1
    assert report.legacy_glyph_pages == [1]
    assert report.unplaced == []
    assert report.guided_placed == report.guided_values == 1
    assert _black_share(out, value_rect) > 0.9
    with fitz.open(out) as written:
        assert written[0].get_text().strip() == ""
    assert MOBILE not in repr(report.as_dict())


def test_an_invisible_preeti_print_does_not_place_the_value(tmp_path, blind_ocr):
    # Only ink credits: the same keystrokes in render mode 3 leave the value unplaced.
    doc = _preeti_page(MOBILE_PREETI, render_mode=3)
    src = tmp_path / "invisible.pdf"
    doc.save(src)

    report = redact_pdf(
        src,
        None,
        mode=RedactionMode.STRICT,
        ocr=True,
        dry_run=True,
        transcript=TRANSCRIPT,
    )

    assert report.unplaced == [
        {"page": None, "kind": "PHONE-NO", "shape": "##########"}
    ]


def test_a_covered_preeti_print_does_not_place_the_value(tmp_path, blind_ocr):
    doc = _preeti_page(MOBILE_PREETI)
    page = doc[0]
    box = _keystroke_rect(page, MOBILE_PREETI)
    page.draw_rect(box, color=(1, 1, 1), fill=(1, 1, 1), overlay=True)
    src = tmp_path / "covered.pdf"
    doc.save(src)

    report = redact_pdf(
        src,
        None,
        mode=RedactionMode.STRICT,
        ocr=True,
        dry_run=True,
        transcript=TRANSCRIPT,
    )

    assert report.unplaced == [
        {"page": None, "kind": "PHONE-NO", "shape": "##########"}
    ]


def test_a_preeti_value_the_page_does_not_print_stays_unplaced(tmp_path, blind_ocr):
    other = "९८४११११११११"[:10].translate(_TO_PREETI_DIGITS)
    doc = _preeti_page(other)
    src = tmp_path / "other.pdf"
    doc.save(src)

    report = redact_pdf(
        src,
        None,
        mode=RedactionMode.STRICT,
        ocr=True,
        dry_run=True,
        transcript=TRANSCRIPT,
    )

    assert report.guided_placed == 0
    assert len(report.unplaced) == 1


def test_a_labelled_preeti_value_with_no_transcript_is_still_burned(
    tmp_path, blind_ocr
):
    # The rules read the decoded glyphs too: a labelled citizenship number in Preeti is
    # found and burned even when no transcript names it.
    # Preeti prints a slash with its "÷" key ("/" is the letter र).
    citizenship = "१२३४५/६७८".translate(_TO_PREETI_DIGITS).replace("/", "÷")
    doc = _preeti_page(f"gf=k|=g+= {citizenship}")
    src = tmp_path / "cit.pdf"
    doc.save(src)
    value_rect = _keystroke_rect(doc[0], citizenship)
    out = tmp_path / "out.pdf"

    report = redact_pdf(src, out, mode=RedactionMode.STRICT, ocr=True)

    assert report.values_removed >= 1
    assert _black_share(out, value_rect) > 0.9


def test_a_preeti_birth_date_label_decodes_in_logical_order_and_its_date_is_burned(
    tmp_path, blind_ocr
):
    # `hGd ldlt` is जन्म मिति only when the word is decoded whole: glyph by glyph the
    # short i cannot move before its consonant (`िमित`), and the DOB rule misses the label
    # (CodeRabbit on likhit#149). No transcript: only the rules can find the date.
    date = "@)$)÷)%÷!@"  # २०४०/०५/१२
    doc = _preeti_page(f"hGd ldlt {date}")
    decoders = pdf_module.legacy_font_decoders(doc)
    text, rects = pdf_module.legacy_glyph_map(doc[0], decoders)
    assert "जन्म मिति २०४०/०५/१२" in text
    # The date's digits keep their own glyph boxes even though the label reordered.
    start = text.index("२०४०/०५/१२")
    raw_text, raw_rects = pdf_module.page_glyph_map(doc[0])
    raw_start = raw_text.index(date)
    assert (
        rects[start : start + len(date)] == raw_rects[raw_start : raw_start + len(date)]
    )
    src = tmp_path / "dob.pdf"
    doc.save(src)
    value_rect = _keystroke_rect(doc[0], date)
    out = tmp_path / "out.pdf"

    report = redact_pdf(src, out, mode=RedactionMode.STRICT, ocr=True)

    assert report.values_removed >= 1
    assert _black_share(out, value_rect) > 0.9


def test_a_double_struck_print_counts_once(tmp_path, blind_ocr):
    # The same keystrokes drawn twice at the same place (fake bold): one print. The
    # transcript needs two copies, so one stays unplaced (CodeRabbit on likhit#149).
    doc = _preeti_page(MOBILE_PREETI)
    page = doc[0]
    box = _keystroke_rect(page, MOBILE_PREETI)
    page.insert_text(
        (box.x0 + 0.3, box.y1 - 3.1), MOBILE_PREETI, fontname="helv", fontsize=11
    )
    _rename_base_fonts(doc, "ABCDEF+Times")
    src = tmp_path / "bold.pdf"
    doc.save(src)

    report = redact_pdf(
        src,
        None,
        mode=RedactionMode.STRICT,
        ocr=True,
        dry_run=True,
        transcript=TRANSCRIPT + TRANSCRIPT,
    )

    assert report.guided_placed == 1
    assert len(report.unplaced) == 1


def test_a_preeti_print_outside_the_page_box_does_not_place_the_value(
    tmp_path, blind_ocr
):
    # Glyphs outside the page box are not rendered, so they are not ink a reader sees
    # and cannot credit the value (CodeRabbit on likhit#149).
    doc = _preeti_page("g]kfn")
    doc[0].insert_text((60, 900), MOBILE_PREETI, fontname="helv", fontsize=11)
    _rename_base_fonts(doc, "ABCDEF+Times")
    decoders = pdf_module.legacy_font_decoders(doc)
    text, _rects = pdf_module.legacy_glyph_map(doc[0], decoders)
    assert MOBILE not in text
    src = tmp_path / "off.pdf"
    doc.save(src)

    report = redact_pdf(
        src,
        None,
        mode=RedactionMode.STRICT,
        ocr=True,
        dry_run=True,
        transcript=TRANSCRIPT,
    )

    assert report.guided_placed == 0


def test_english_in_a_content_detected_legacy_font_is_not_decoded():
    # Conversion keeps readable English set in a face it chose by content; so does the
    # glyph map, or the punctuation decodes to a phone number (CodeRabbit on likhit#149).
    doc = _preeti_page("The pattern is (*%!@#$%^& for every reader of this page")
    decoders = pdf_module.legacy_font_decoders(doc)
    assert decoders

    text, _rects = pdf_module.legacy_glyph_map(doc[0], decoders)

    assert "The pattern is" in text
    assert "९८५१२३४५६७" not in text


def test_an_invisible_number_over_visible_text_is_not_credited(tmp_path, blind_ocr):
    # Stripping the text layer removes the visible text's pixels too; they are not the
    # invisible number's ink (CodeRabbit on likhit#149).
    doc = _preeti_page("g]kfn")
    page = doc[0]
    page.insert_text((60, 700), "WWWWWWWWWW", fontname="helv", fontsize=11)
    page.insert_text(
        (60, 700), MOBILE_PREETI, fontname="helv", fontsize=11, render_mode=3
    )
    _rename_base_fonts(doc, "ABCDEF+Times")
    decoders = pdf_module.legacy_font_decoders(doc)
    text, _rects = pdf_module.legacy_glyph_map(doc[0], decoders)
    assert MOBILE not in text
    src = tmp_path / "over.pdf"
    doc.save(src)

    report = redact_pdf(
        src,
        None,
        mode=RedactionMode.STRICT,
        ocr=True,
        dry_run=True,
        transcript=TRANSCRIPT,
    )

    assert report.guided_placed == 0


def test_an_invisible_number_on_the_same_boxes_as_visible_text_is_not_credited(
    tmp_path, blind_ocr
):
    # A monospaced face gives the visible letters and the invisible number IDENTICAL
    # glyph boxes: one box carrying two different characters is no evidence of either's
    # ink (pr-agent on likhit#149).
    # A monospaced base font throughout, so the renamed face keeps every box.
    doc = _preeti_page("g]kfn", font_name="Courier")
    page = doc[0]
    page.insert_text((60, 700), "WWWWWWWWWW", fontname="cour", fontsize=11)
    page.insert_text(
        (60, 700), MOBILE_PREETI, fontname="cour", fontsize=11, render_mode=3
    )
    _rename_base_fonts(doc, "Courier")
    raw, raw_rects = pdf_module.page_glyph_map(doc[0])
    by_box: dict = {}
    for ch, rect in zip(raw, raw_rects):
        if rect is not None and ch in "W" + MOBILE_PREETI:
            by_box.setdefault(pdf_module._rect_key(rect), set()).add(ch)
    # The fixture really prints the two lines on identical boxes.
    assert sum(len(chars) == 2 for chars in by_box.values()) == len(MOBILE_PREETI)
    decoders = pdf_module.legacy_font_decoders(doc)
    text, _rects = pdf_module.legacy_glyph_map(doc[0], decoders)
    assert MOBILE not in text
    src = tmp_path / "same-boxes.pdf"
    doc.save(src)

    report = redact_pdf(
        src,
        None,
        mode=RedactionMode.STRICT,
        ocr=True,
        dry_run=True,
        transcript=TRANSCRIPT,
    )

    assert report.guided_placed == 0


def test_a_low_contrast_labelled_preeti_value_with_no_transcript_is_still_burned(
    tmp_path, blind_ocr
):
    # Light-gray ink (0.8 on white) is readable: it must stay in the decoded glyph map
    # so the rules find it without a transcript (pr-agent on likhit#149).
    citizenship = "१२३४५/६७८".translate(_TO_PREETI_DIGITS).replace("/", "÷")
    doc = _preeti_page(f"gf=k|=g+= {citizenship}", color=(0.8, 0.8, 0.8))
    decoders = pdf_module.legacy_font_decoders(doc)
    text, _rects = pdf_module.legacy_glyph_map(doc[0], decoders)
    assert "१२३४५" in text
    src = tmp_path / "gray.pdf"
    doc.save(src)
    value_rect = _keystroke_rect(doc[0], citizenship)
    out = tmp_path / "out.pdf"

    report = redact_pdf(src, out, mode=RedactionMode.STRICT, ocr=True)

    assert report.values_removed >= 1
    assert _black_share(out, value_rect) > 0.9


def test_a_date_glued_to_a_reordered_label_keeps_its_digits(tmp_path, blind_ocr):
    # `ldlt@)$)…` is one word: the reordered letters get the word's box, the digits keep
    # their own boxes inside it. That containment is no overprint -- every glyph is
    # visible -- so the date stays readable for the rules (pr-agent on likhit#149).
    date = "@)$)÷)%÷!@"  # २०४०/०५/१२
    doc = _preeti_page(f"hGd ldlt{date}")
    decoders = pdf_module.legacy_font_decoders(doc)
    text, _rects = pdf_module.legacy_glyph_map(doc[0], decoders)
    assert "२०४०/०५/१२" in text
    src = tmp_path / "glued.pdf"
    doc.save(src)
    value_rect = _keystroke_rect(doc[0], date)
    out = tmp_path / "out.pdf"

    report = redact_pdf(src, out, mode=RedactionMode.STRICT, ocr=True)

    assert report.values_removed >= 1
    assert _black_share(out, value_rect) > 0.9


def _english_with_a_preeti_copy(*, invisible: bool) -> fitz.Document:
    """English punctuation in Helvetica, and the same keystrokes on the same boxes in a
    font named Preeti (the same metrics, embedded under another name)."""

    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    line = f"The pattern is {MOBILE_PREETI}"
    page.insert_text((60, 100), line, fontname="helv", fontsize=11)
    page.insert_font(fontname="F9", fontbuffer=fitz.Font("helv").buffer)
    page.insert_text(
        (60, 100), line, fontname="F9", fontsize=11, render_mode=3 if invisible else 0
    )
    for xref in range(1, doc.xref_length()):
        if (
            doc.xref_get_key(xref, "Type")[1] == "/Font"
            and doc.xref_get_key(xref, "BaseFont")[1] != "/Helvetica"
        ):
            doc.xref_set_key(xref, "BaseFont", "/Preeti")
    return fitz.open("pdf", doc.tobytes())


def test_an_invisible_preeti_copy_of_visible_english_keystrokes_is_not_credited(
    tmp_path, blind_ocr
):
    # The raw keystrokes and boxes are identical; only the decoded copy is a number, and
    # its "ink" is the English line's (pr-agent on likhit#149).
    doc = _english_with_a_preeti_copy(invisible=True)
    raw, raw_rects = pdf_module.page_glyph_map(doc[0])
    first, second = raw.index("("), raw.index("(", raw.index("(") + 1)
    assert raw_rects[first] == raw_rects[second]  # the fixture really coincides
    decoders = pdf_module.legacy_font_decoders(doc)
    text, _rects = pdf_module.legacy_glyph_map(doc[0], decoders)
    assert MOBILE not in text
    src = tmp_path / "copy.pdf"
    doc.save(src)

    report = redact_pdf(
        src,
        None,
        mode=RedactionMode.STRICT,
        ocr=True,
        dry_run=True,
        transcript=TRANSCRIPT,
    )

    assert report.guided_placed == 0


def test_coloured_legacy_glyphs_on_a_panel_of_the_same_gray_are_visible(
    tmp_path, blind_ocr
):
    # Red ink on a green panel of (nearly) the same gray level is plainly visible; a
    # grayscale comparison would mask it and the rules would miss the value
    # (pr-agent on likhit#149).
    red, green = (1.0, 0.0, 0.0), (0.0, 0.59, 0.0)  # both gray 129 in MuPDF
    citizenship = "१२३४५/६७८".translate(_TO_PREETI_DIGITS).replace("/", "÷")
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    y = 100.0
    for line in _PREETI_LINES * 3:
        page.insert_text((60, y), line, fontname="helv", fontsize=11)
        y += 18
    page.draw_rect(fitz.Rect(40, y, 560, y + 30), color=green, fill=green)
    page.insert_text(
        (60, y + 18),
        f"gf=k|=g+= {citizenship}",
        fontname="helv",
        fontsize=11,
        color=red,
    )
    _rename_base_fonts(doc, "ABCDEF+Times")
    decoders = pdf_module.legacy_font_decoders(doc)
    text, _rects = pdf_module.legacy_glyph_map(doc[0], decoders)
    assert "१२३४५" in text
    src = tmp_path / "colour.pdf"
    doc.save(src)
    value_rect = _keystroke_rect(doc[0], citizenship)
    out = tmp_path / "out.pdf"

    report = redact_pdf(src, out, mode=RedactionMode.STRICT, ocr=True)

    assert report.values_removed >= 1
    assert _black_share(out, value_rect) > 0.9
