"""``ActualText``, ``Alt`` and ``E`` hold a second copy of the page's text.

``apply_redactions`` deletes glyphs and can leave that copy behind, where no text extractor
shows it but anyone who opens the content stream can read it. Every name and number here is
made up.
"""

from __future__ import annotations

import os
import re

import fitz
import pytest

from likhit.privacy import RedactionMode, redact_pdf
from likhit.privacy import pdf as pdf_module

FONT = "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf"
pytestmark = pytest.mark.skipif(
    not os.path.exists(FONT), reason="no Devanagari system font"
)

LABEL = "नागरिकता नं. "
VALUE = "१२-३४-५६-७८९०१"
NAME = "कमल उदाहरण"
HIDDEN_KEY = re.compile(rb"/(?:ActualText|Alt|E)\s*[(<]")


def _hex(text: str) -> bytes:
    return b"<FEFF" + text.encode("utf-16-be").hex().upper().encode() + b">"


def _wrap(doc, xref: int, properties: bytes) -> None:
    doc.update_stream(
        xref, b"/Span " + properties + b" BDC\n" + doc.xref_stream(xref) + b"\nEMC\n"
    )


def _page(doc, pieces: list[str], *, key: bytes = b"ActualText") -> fitz.Page:
    """One line, one content stream per piece, each with its own hidden copy."""

    font = fitz.Font(fontfile=FONT)
    page = doc.new_page()
    page.insert_font(fontname="dev", fontfile=FONT)
    page.insert_text((72, 120), NAME, fontname="dev", fontsize=12)
    x = 72.0
    for piece in pieces:
        before = set(page.get_contents())
        page.insert_text((x, 72), piece, fontname="dev", fontsize=12)
        (new,) = (
            xref
            for xref in set(page.get_contents()) - before
            if b"BT" in doc.xref_stream(xref)
        )
        _wrap(doc, new, b"<</" + key + _hex(piece) + b">>")
        x += font.text_length(piece, fontsize=12)
    return page


def _raw(path) -> bytes:
    """Every object and every decoded non-image stream of the file."""

    parts = []
    with fitz.open(path) as doc:
        for xref in range(1, doc.xref_length()):
            source = doc.xref_object(xref, ascii=True)
            parts.append(source.encode())
            if doc.xref_is_stream(xref) and "/FontFile" not in source:
                if doc.xref_get_key(xref, "Subtype")[1] != "/Image":
                    parts.append(doc.xref_stream(xref) or b"")
    return b"\n".join(parts)


def _assert_only_boxes_changed(source, out) -> None:
    with fitz.open(source) as a, fitz.open(out) as b:
        assert len(a) == len(b)
        for before, after in zip(a, b):
            old = before.get_pixmap(dpi=100, colorspace=fitz.csGRAY).samples
            new = after.get_pixmap(dpi=100, colorspace=fitz.csGRAY).samples
            assert len(old) == len(new)
            # A pixel is as it was, or it is under (or on the soft edge of) a black box.
            assert all(n == o or n < o for o, n in zip(old, new))
            assert sum(n != o for o, n in zip(old, new)) < len(old) * 0.02


@pytest.mark.parametrize(
    "pieces",
    [
        [LABEL + VALUE],
        [LABEL, *(VALUE[i : i + 2] for i in range(0, len(VALUE), 2))],
    ],
    ids=["whole-words", "short-pieces"],
)
@pytest.mark.parametrize("key", [b"ActualText", b"Actual#54ext", b"Alt", b"E"])
def test_the_hidden_copy_goes_with_the_value(tmp_path, pieces, key):
    source, out = tmp_path / "in.pdf", tmp_path / "out.pdf"
    with fitz.open() as doc:
        _page(doc, pieces, key=key)
        doc.save(source)

    report = redact_pdf(source, out, mode=RedactionMode.IDENTIFIERS)

    assert report.values_removed == 1
    raw = _raw(out)
    assert not HIDDEN_KEY.search(raw) and b"#54" not in raw
    for piece in pieces:
        assert _hex(piece)[1:-1] not in raw.upper()
    _assert_only_boxes_changed(source, out)


def test_forms_named_properties_and_the_structure_tree_are_cleaned(tmp_path):
    source, out = tmp_path / "in.pdf", tmp_path / "out.pdf"
    secret = _hex(VALUE)
    with fitz.open() as inner, fitz.open() as doc:
        _page(inner, [LABEL + VALUE])
        first = _page(doc, [LABEL + VALUE]).xref
        # A page nothing is redacted on still has to lose its hidden text.
        second = _page(doc, [NAME])
        second.show_pdf_page(fitz.Rect(0, 300, 300, 700), inner, 0)

        # A property list held in the page's resources, its text in an object of its own.
        text = doc.get_new_xref()
        doc.update_object(text, secret.decode())
        kind, resources = doc.xref_get_key(second.xref, "Resources")
        assert kind == "xref"
        doc.xref_set_key(
            int(resources.split()[0]),
            "Properties",
            f"<</MC0<</ActualText {text} 0 R>>>>",
        )
        _wrap(doc, second.get_contents()[0], b"/MC0")

        root, element = doc.get_new_xref(), doc.get_new_xref()
        doc.update_object(root, f"<</Type/StructTreeRoot/K {element} 0 R>>")
        value = secret.decode()
        doc.update_object(
            element,
            f"<</Type/StructElem/S/Figure/P {root} 0 R/Pg {first} 0 R/Alt{value}"
            f"/K[<</Type/StructElem/S/Span/E{value}/ActualText(a \\(b\\) (c))>>]>>",
        )
        doc.xref_set_key(doc.pdf_catalog(), "StructTreeRoot", f"{root} 0 R")
        doc.save(source)

    # The form's own glyphs are redacted too, so every copy of the value must be gone.
    redact_pdf(source, out, mode=RedactionMode.IDENTIFIERS)

    raw = _raw(out)
    assert not re.search(rb"/(?:ActualText|Alt|E)\b", raw)
    assert secret[1:-1] not in raw.upper()
    assert b"/StructElem" in raw and b"/Figure" in raw, "the tree itself is kept"
    _assert_only_boxes_changed(source, out)


def test_text_that_only_looks_like_a_key_is_kept():
    shown = b"(see /ActualText (x) here) Tj /E 1 0 R % /Alt (note)\n"
    image = b"BI /W 1 /H 1 /BPC 8 /CS /G ID /E(x) EI "
    assert pdf_module._drop_hidden_text(shown + image) == (shown + image, 0)


@pytest.mark.parametrize("key", [b"ActualText", b"Alt", b"E"])
def test_verify_refuses_a_file_that_still_has_hidden_text(tmp_path, monkeypatch, key):
    source, out = tmp_path / "in.pdf", tmp_path / "out.pdf"
    with fitz.open() as doc:
        # Nothing on this page is redacted, so only the hidden text can refuse it.
        _page(doc, [NAME], key=key)
        doc.save(source)
    monkeypatch.setattr(pdf_module, "_strip_page_hidden_text", lambda page: 0)
    monkeypatch.setattr(pdf_module, "_strip_hidden_text", lambda doc: 0)

    with pytest.raises(ValueError, match="hidden text"):
        redact_pdf(source, out, mode=RedactionMode.IDENTIFIERS)
    assert not out.exists()
