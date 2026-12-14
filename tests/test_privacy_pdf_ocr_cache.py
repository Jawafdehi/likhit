"""ocr_char_locator reuses a read of identical pixels: Tesseract runs once per distinct render."""

from __future__ import annotations

import subprocess

import fitz
import pytest

from likhit.privacy import pdf_ocr

_HOCR = (
    "<span class='ocr_line'><span class='ocrx_word'>"
    "<span class='ocrx_cinfo' title='x_bboxes 100 100 140 160; x_conf 90'>9</span>"
    "<span class='ocrx_cinfo' title='x_bboxes 140 100 180 160; x_conf 90'>8</span>"
    "</span></span>"
)


@pytest.fixture
def tesseract(monkeypatch):
    calls = []

    def run(argv, **kwargs):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 0, _HOCR.encode(), b"")

    pdf_ocr._OCR_CACHE.clear()
    monkeypatch.setattr(pdf_ocr.shutil, "which", lambda _exe: "/usr/bin/tesseract")
    monkeypatch.setattr(pdf_ocr.subprocess, "run", run)
    yield calls
    pdf_ocr._OCR_CACHE.clear()


def _doc(*texts, rotate=0):
    doc = fitz.open()
    for t in texts:
        page = doc.new_page(width=300, height=300)
        page.insert_text((50, 100), t)
        page.set_rotation(rotate)
    return doc


def test_same_render_is_read_once(tesseract):
    doc = _doc("9841234567")
    first = pdf_ocr.ocr_char_locator(doc[0])
    second = pdf_ocr.ocr_char_locator(doc[0])
    # The refused document's second pass opens the file again: same pixels, still one read.
    again = pdf_ocr.ocr_char_locator(fitz.open("pdf", doc.tobytes())[0])
    assert len(tesseract) == 1
    assert first == second == again


def test_different_pixels_or_settings_are_read_again(tesseract):
    doc = _doc("9841234567", "9800000000")
    pdf_ocr.ocr_char_locator(doc[0])
    pdf_ocr.ocr_char_locator(
        doc[1]
    )  # another page's pixels: never reuses page 1's read
    pdf_ocr.ocr_char_locator(doc[0], lang="nep", psm="6")  # the second-read settings
    pdf_ocr.ocr_char_locator(doc[0], dpi=pdf_ocr.OCR_SECOND_READ_DPI)
    assert len(tesseract) == 4


def test_cached_read_of_a_rotated_page_matches_a_fresh_one(tesseract):
    doc = _doc("9841234567", rotate=90)
    fresh = pdf_ocr.ocr_char_locator(doc[0])
    cached = pdf_ocr.ocr_char_locator(doc[0])
    assert len(tesseract) == 1
    assert cached.rects == fresh.rects and cached.rects[0] is not None
    # Derotation applied once, not stacked on the cached boxes.
    assert pdf_ocr.ocr_char_locator(doc[0]).rects == fresh.rects


def test_mutating_a_returned_box_does_not_change_the_cache(tesseract):
    doc = _doc("9841234567")
    first = pdf_ocr.ocr_char_locator(doc[0])
    before = fitz.Rect(first.rects[0])
    first.rects[0].x0 -= 50  # a burn pads its box in place
    assert pdf_ocr.ocr_char_locator(doc[0]).rects[0] == before


def test_cache_is_bounded(tesseract, monkeypatch):
    monkeypatch.setattr(pdf_ocr, "OCR_CACHE_PAGES", 2)
    doc = _doc("1111111111", "2222222222", "3333333333")
    for n in range(3):
        pdf_ocr.ocr_char_locator(doc[n])
    assert len(pdf_ocr._OCR_CACHE) == 2
    pdf_ocr.ocr_char_locator(doc[0])  # evicted first, so read again
    assert len(tesseract) == 4
