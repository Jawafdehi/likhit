"""Redact a PDF into a redacted PDF, under the same discipline :mod:`likhit.privacy.tree`
applies to a directory of transcripts -- plus four rules a PDF needs and text does not.

🛑 **1. Never in place, and never an incremental save.** The first half is
:mod:`~likhit.privacy.tree`'s rule 1. The second is specific to this format and is the easiest
way to ship a file that looks redacted and is not: ``Document.save(incremental=True)`` appends
a revision and **leaves the original content recoverable inside the same file**. Every save
here is a full save with ``garbage=4``.

🛑 **2. A refusal is a result.** Only a page whose text layer is Unicode Devanagari can be
redacted by this module. A legacy-encoded page decodes to Latin-looking bytes, so the
detectors find almost nothing in it -- measured on two CIAA reports, the text layer yields
**1 and 4** high-precision hits where likhit's decoded output yields **16 and 62**, and the
survivors are the ASCII email addresses in both cases. So on those pages "no targets found" is
not evidence of no personal data, and emitting the page unchanged would be the failure this
whole module exists to prevent. Those pages refuse the document. This is the same argument
``likhit-redact scan`` already makes about an empty tree.

🛑 **3. PII lives outside the content stream.** Metadata, XMP, embedded attachments,
annotations, form fields and bookmarks all survive every redaction annotation ever applied,
because none of them is in the stream the annotation covers. They are swept here, because a
document redacted in the only place anyone looked is worse than one nobody redacted. The
transcript passes never see these surfaces at all -- conversion reads the page -- so this
module is the only place in the package that can.

🛑 **4. A removal is visible.** ``Page.add_redact_annot`` fills with **white** unless told
otherwise, so the default output is a document with silent gaps in it: the value is genuinely
gone, and a reader cannot tell whether we removed something, the scanner dropped a line, or
the court left the field blank. That is the wrong default anywhere and a worse one in an
accountability archive, where the published document is evidence and an unexplained hole in
it is a question nobody can answer. NSA's *Redacting with Confidence* makes the same point
from the other side -- if deletion disturbs the layout, put filler of comparable size in its
place -- and every court redaction guideline assumes a mark a reader can see. So every
rectangle is filled with :data:`REDACTION_FILL`, which is black, and the shape of the mark
carries what the gap could not: that a removal happened, and roughly how much.

What this module does **not** do on its own is the other two page classes: legacy-encoded
text needs likhit's own font decode plumbed through to glyph rectangles, and a pure scan needs
bounding-box OCR, which likhit's LLM-vision OCR cannot provide because it returns text without
coordinates. By default both refuse loudly rather than silently passing a page through. With
``ocr=True`` they are read by Tesseract instead (:mod:`likhit.privacy.pdf_ocr`) and burned:
a scan in its pixels with its whole text layer removed, a legacy page by replacing it with a
burned render. ``transcript`` adds the values the text path removed, so the PDF never shows
what the published transcript hides.
"""

from __future__ import annotations

import re
from collections import Counter
from functools import partial
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any

import fitz

from collections.abc import Callable, Mapping

from . import pdf_ocr
from .contact import iter_contact_targets
from .modes import DEFAULT_MODE, RedactionMode
from .redact import iter_inline_targets
from .text import redact_text

#: What a removed value is replaced with on the page: an opaque black rectangle, module
#: rule 4.
#:
#: 🛑 **The default is white, and white is indistinguishable from "nothing was here".**
#: ``add_redact_annot(rect)`` with no ``fill`` paints the span in white and leaves the page
#: looking untouched. The redaction is real either way -- the glyphs are gone from the
#: content stream -- so this is not a disclosure, it is a *legibility* defect, which is why
#: it survived a review that was looking for leaks.
#:
#: ⚠️ **No text label is written into the box, and that is a deliberate limit rather than a
#: later nicety.** ``add_redact_annot(text=...)`` renders with a base-14 font, which has no
#: Devanagari, so a Nepali marker comes out as a row of empty boxes; and a Latin one
#: (`[REDACTED]`, 10 characters) does not fit the span of the 10-digit value it replaces, so
#: PyMuPDF shrinks it until it does or clips it. A clipped label is worse than no label: it
#: looks like a rendering fault in our output rather than a statement about it. The typed
#: marker lives where it can be set in full -- `[REDACTED:PHONE-NO]` in the transcript -- and
#: the box says *that* a removal happened, with the journal saying of what kind.
REDACTION_FILL = (0.0, 0.0, 0.0)

#: Devanagari, as a character class. A page's ratio of these to its total characters is what
#: separates a page likhit never needed to touch from one whose bytes are a legacy font.
_TEXT_LAYER_DEVANAGARI = re.compile(r"[ऀ-ॿ]")

#: A page at or above this ratio is treated as Unicode text.
#:
#: 🛑 Measured, not chosen: across 1,283 pages of five documents the distribution is sharply
#: bimodal. Legacy pages sit at **exactly 0%** (nirnaya 2/2, kanunpatrika 128/128, the 23rd
#: CIAA report 534/542) and Unicode pages above 20% (aarop-patra 67/67, the 34th report
#: 527/544). Only **10 pages of 1,283** land in between, and every one of them refuses rather
#: than being guessed at -- a mixed page may be part legacy, and the cost of being wrong in
#: that direction is publishing an identifier.
UNICODE_DEVANAGARI_RATIO = 0.20

#: A page on which images cover at least this share of the area is a scan, whatever its text
#: layer says (scanners add an invisible OCR layer). Measured on the JAW-167 corpus: scanned
#: charge sheets are ~1.0 (one full-page raster), born-digital pages with a logo or a stamp
#: well under 0.2, so the cut sits in a wide empty gap.
IMAGE_PAGE_COVERAGE = 0.5

#: Render resolution of a flattened page. 200 dpi keeps 10-pt Devanagari legible (matras
#: included) at roughly a third of the bytes of 300 dpi.
FLATTEN_DPI = 200

#: JPEG quality for gray/colour images re-encoded after pixel redaction. 75 is libjpeg's
#: default; on the JAW-167 corpus the total size went from 52.8 MB in to 50.9 MB out.
REENCODE_JPEG_QUALITY = 75

#: OCR re-reads of the written file. The JAW-167 corpus needed a second round on 2 pages of
#: 255 (a box changes the segmentation of its line) and never a third.
RESIDUE_ROUNDS = 2


class PageClass(str, Enum):
    """What can be done with one page, which is a question about its text layer."""

    #: Unicode Devanagari text. Redactable by this module today.
    UNICODE = "unicode"
    #: A text layer that is not Unicode Devanagari -- a legacy pre-Unicode font.
    #:
    #: 🛑 **likhit already decodes these; what is missing is provenance, not decoding.**
    #: ``decode_with_legacy_map`` is string-to-string, so which glyph produced which output
    #: character is discarded -- and that mapping is exactly what redaction needs.
    #:
    #: The good news, measured against ``npttf2utf``'s Preeti table: **every value this
    #: package removes is a digit run, and digits decode 1:1 and are never reordered.** All
    #: ten Devanagari digits come from the shifted number row ``!@#$%^&*()``, each to a
    #: single distinct codepoint, and neither the ``pre-rules`` nor the ``post-rules``
    #: reordering groups mentions a digit at all. The one-to-many complexity -- 56 of 136
    #: entries -- is consonant ligatures, which only ever occur in the *labels*. So the
    #: k-th decoded digit corresponds to the k-th digit-producing glyph, and the glyph
    #: rectangles are already correct on these pages (1,245 of them on ``samples/nirnaya.pdf``
    #: page 1, every one with a bbox).
    #:
    #: This class therefore refuses because the work is **unbuilt, not impossible**, and
    #: refusing is the only safe state until it is built.
    LEGACY = "legacy"
    #: No text layer, but ink on the page. Needs bounding-box OCR.
    SCANNED = "scanned"
    #: No text and no images. Nothing to redact, and that is a measurement rather than an
    #: assumption -- a cover sheet with a scanned stamp is :data:`SCANNED`, not this.
    BLANK = "blank"

    @property
    def is_redactable(self) -> bool:
        return self is PageClass.UNICODE

    @property
    def needs_work(self) -> bool:
        """Does this page block the document? ``BLANK`` does not; the other two do."""
        return self in (PageClass.LEGACY, PageClass.SCANNED)


def classify_text_layer(
    page: fitz.Page, text: str | None = None, *, trusted_unicode: bool = False
) -> PageClass:
    """Which of the four classes this page is.

    🛑 **Classified from :func:`page_glyph_map`'s text, not from ``page.get_text()``.** The
    two do not see the same characters: a bare ``get_text()`` takes PyMuPDF's default flag
    word, which sets ``TEXT_MEDIABOX_CLIP``, while this module's extraction passes
    ``flags=fitz.TEXT_PRESERVE_WHITESPACE`` and therefore does not clip. Classifying on one
    and redacting on the other would leave a gap exactly the width of the difference --
    a page could be called ``BLANK`` on its clipped text while the glyph map carries
    an identifier outside the mediabox.

    ``text`` is accepted so a caller that already built the map does not build it twice; it
    must be that same text, which is why this is not a general "classify this string".

    ``trusted_unicode`` changes ONE decision: a page with text whose Devanagari share is
    below :data:`UNICODE_DEVANAGARI_RATIO` is :data:`PageClass.UNICODE` instead of
    :data:`PageClass.LEGACY`. The ratio cannot tell an English page from a legacy-font one
    (both are Latin codepoints); the caller can, when it produced the text layer itself
    from Unicode text. See :func:`redact_pdf` for that contract. ``BLANK`` and ``SCANNED``
    are decided before the ratio and never change, and a page that images mostly cover
    stays ``LEGACY``: a scanner's invisible OCR layer is Latin too, and trusting it would
    redact the text layer while the picture a reader sees kept every value.
    """

    if text is None:
        text = page_glyph_map(page)[0]
    text = text.strip()
    if not text:
        # Images OR vector drawings: a page can carry a scanned stamp as either, and both
        # are ink that may be a signature, a seal or a handwritten number.
        # get_image_info, not get_images: an INLINE image (BI ... EI) is ink too, and
        # get_images does not list it -- a text-free inline scan was called BLANK.
        has_ink = bool(page.get_image_info()) or bool(page.get_drawings())
        return PageClass.SCANNED if has_ink else PageClass.BLANK
    if (
        len(_TEXT_LAYER_DEVANAGARI.findall(text)) / len(text)
        >= UNICODE_DEVANAGARI_RATIO
    ):
        return PageClass.UNICODE
    if trusted_unicode and not _is_image_page(page):
        return PageClass.UNICODE
    return PageClass.LEGACY


@dataclass
class PdfRedactionReport:
    """What a run did, in the shape a journal is written from."""

    pages: int = 0
    pages_by_class: Counter = field(default_factory=Counter)
    pages_changed: int = 0
    values_removed: int = 0
    rects_applied: int = 0
    #: Values removed from annotations, form fields and bookmarks. Counted apart from
    #: :attr:`values_removed`, which is the page count and is what ``rects_applied`` pairs
    #: with -- a value taken out of a sticky note has no rectangle and changed no page.
    outside_content_removed: int = 0
    annotations_deleted: int = 0
    counters: Counter = field(default_factory=Counter)
    #: One row per removed value: kind and shape, never the value. Same rule as
    #: :mod:`likhit.privacy.tree` -- a record of what was removed has to be publishable
    #: beside the thing it was removed from.
    span_shapes: list[dict] = field(default_factory=list)
    #: Pages this module cannot redact, with the class that blocked them.
    blocked_pages: list[dict] = field(default_factory=list)
    #: How each page was redacted: ``vector`` (glyphs deleted), ``image`` (a scan, burned
    #: into its pixels, text layer stripped), ``flatten`` (replaced by a burned render) or
    #: ``blank``. Only ``vector`` and ``blank`` occur without ``ocr=True``.
    pages_by_path: Counter = field(default_factory=Counter)
    #: Values the page transcripts' text redaction removes, and how many of them were
    #: placed on their page by an exact match.
    guided_values: int = 0
    guided_placed: int = 0
    #: Guided values with no exact match on any read: page, kind and masked shape.
    unplaced: list[dict] = field(default_factory=list)
    #: Boxes added by the OCR re-read of the written file (see ``_residue_pass``).
    residue_boxes: int = 0
    #: Whether the caller vouched for the text layer (``redact_pdf(trusted_unicode=True)``),
    #: and the 1-based pages that were Unicode only because of it -- below the Devanagari
    #: ratio, so they would have been ``legacy`` without it.
    trusted_unicode: bool = False
    trusted_unicode_pages: list[int] = field(default_factory=list)
    #: ``redact_pdf(unplaced_fallback=...)``: ``None`` (off), ``"line"`` or ``"page"``.
    unplaced_fallback: str | None = None
    #: Unplaced guided values the fallback re-located fuzzily and blacked out with their
    #: whole line: page, kind and masked shape (never the value).
    fallback_lines: list[dict] = field(default_factory=list)
    #: 1-based pages the fallback replaced by a "page withheld" placeholder.
    withheld_pages: list[int] = field(default_factory=list)
    #: 1-based scan pages whose text layer survived stripping (text outside the page box,
    #: in a form XObject, ...) and that were replaced by a burned render of themselves.
    text_layer_rasterised_pages: list[int] = field(default_factory=list)
    #: 1-based legacy-font pages whose glyphs were decoded in place and read beside OCR
    #: (:func:`legacy_glyph_map`).
    legacy_glyph_pages: list[int] = field(default_factory=list)
    #: Guided values the (unanchored) transcript has MORE copies of than the document
    #: prints: every print found is burned, and no read of any page shows any further
    #: part of the value (see ``_apply_unplaced_fallback``). Kind, masked shape, copies
    #: placed and copies the transcript has -- never the value.
    transcript_surplus: list[dict] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "pages": self.pages,
            "pages_by_class": dict(sorted(self.pages_by_class.items())),
            "pages_changed": self.pages_changed,
            "values_removed": self.values_removed,
            "rects_applied": self.rects_applied,
            "outside_content_removed": self.outside_content_removed,
            "annotations_deleted": self.annotations_deleted,
            "counters": dict(sorted(self.counters.items())),
            "blocked_pages": self.blocked_pages,
            "pages_by_path": dict(sorted(self.pages_by_path.items())),
            "guided_values": self.guided_values,
            "guided_placed": self.guided_placed,
            "unplaced": self.unplaced,
            "residue_boxes": self.residue_boxes,
            "trusted_unicode": self.trusted_unicode,
            "trusted_unicode_pages": self.trusted_unicode_pages,
            "unplaced_fallback": self.unplaced_fallback,
            "fallback_lines": self.fallback_lines,
            "withheld_pages": self.withheld_pages,
            "text_layer_rasterised_pages": self.text_layer_rasterised_pages,
            "legacy_glyph_pages": self.legacy_glyph_pages,
            "transcript_surplus": self.transcript_surplus,
            "span_shapes": self.span_shapes,
            "no_matched_digits_recorded": True,
        }


def _targets(text: str, mode: RedactionMode, stats: Counter) -> list:
    """Every target in ``text`` for ``mode``, sorted by position and de-duplicated.

    🛑 **The two passes run against the same offsets here, unlike in
    :mod:`likhit.privacy.text`.** There, inline runs first and the contact pass sees its
    *output*, so a value already replaced by a placeholder carries no digits and cannot match
    twice. A PDF has no intermediate text to hand on: both passes read one glyph map, so one
    value can be claimed by both -- a citizenship number that happens to open `98` is a
    citizenship target and a mobile target over the identical span.

    Left alone that is not a disclosure (the rectangle is applied either way) but it is a
    **false record**: the same removal is counted twice in ``values_removed``, written twice
    to ``span_shapes`` and annotated twice. The journal is how this pass's precision is
    measured, so a count that double-reports is worse than no count.

    ⚠️ Only a target **fully covered** by one already accepted is dropped. A merely
    overlapping one is kept, because dropping it could leave the uncovered part of its span
    in the file -- the one outcome this module exists to prevent. Boundary assertions on both
    detectors make a partial overlap unreachable today; this is the safe behaviour if that
    ever stops being true, rather than an assumption that it cannot.
    """

    found: list = []
    if mode.removes_identifiers:
        found.extend(iter_inline_targets(text, stats, mode))
    if mode.removes_contact:
        found.extend(iter_contact_targets(text, stats))

    # Longest-first within a position, so the widest span is the one that gets to cover the
    # narrower duplicates nested inside it rather than the other way round.
    found.sort(key=lambda target: (target.start, -(target.end - target.start)))
    kept: list = []
    for target in found:
        if any(
            accepted.start <= target.start and target.end <= accepted.end
            for accepted in kept
        ):
            stats[f"{target.kind}_refused_duplicate_span"] += 1
            continue
        kept.append(target)
    return kept


def page_glyph_map(
    page: fitz.Page, *, decoders: Mapping[str, Callable[[str], str]] | None = None
) -> tuple[str, list[fitz.Rect | None]]:
    """``(text, rects)`` where ``rects[i]`` is the rectangle of ``text[i]``, or ``None``.

    🛑 **This is the mapping the whole module turns on, and it is not ``search_for``.** An
    earlier version located values with ``page.search_for(value)``, which does plain substring
    matching: on page 66 of ``samples/aarop-patra.pdf`` it returned **3 rectangles for a
    citizenship value the page carries once**, the other two being the same digits sitting
    inside longer figures. Redacting those would have destroyed audit data -- this project's
    redaction history is 572 real hits against 11,215 non-secret values clobbered -- and
    `search_for` offers no way to ask which hit was the one the detector meant.

    Working from the detector's own character offsets removes the question. It also buys two
    things for free: a value broken across a line is still located, and the **label is kept**,
    because the span being removed is the value's own character range rather than whatever
    word happens to contain it.

    ``None`` marks the synthetic newline inserted between lines -- it is in the text so the
    patterns see line structure, but it has no glyph and therefore no rectangle.

    ⚠️ This is the same ``rawdict`` per-glyph geometry that
    :func:`likhit.extractors.font_based._char_position` already pairs characters on. On a
    legacy-encoded page the rectangles here are equally correct and only ``ch["c"]`` is wrong,
    which is why mapping likhit's decode onto this is what unblocks :data:`PageClass.LEGACY`.

    ``decoders`` (font -> legacy decoder) is :func:`legacy_glyph_map`'s view of the same
    extraction -- one ``get_text`` site for both, so the decoded map can never be drawn
    from a different flag word than the one the page is classified and redacted on.
    """

    raw = page.get_text("rawdict", flags=fitz.TEXT_PRESERVE_WHITESPACE)
    chars: list[str] = []
    rects: list[fitz.Rect | None] = []
    cache: dict[tuple[str, str], str] = {}
    content_maps = _content_choices(decoders)
    for block in raw.get("blocks", ()):
        if "lines" not in block:
            continue
        for line in block["lines"]:
            latin = _latin_spans(line["spans"], content_maps)
            for span_index, span in enumerate(line["spans"]):
                glyphs = [
                    (char["c"], fitz.Rect(char["bbox"]))
                    for char in span.get("chars", ())
                ]
                decode = None
                if decoders is not None and not latin[span_index]:
                    font = str(span.get("font", ""))
                    decode = decoders.get(font) or decoders.get(font.split("+", 1)[-1])
                if decode is None:
                    for glyph, rect in glyphs:
                        chars.append(glyph)
                        rects.append(rect)
                    continue
                font = str(span.get("font", ""))
                for token in _legacy_tokens(glyphs):
                    for ch, rect in _decode_token(token, font, decode, cache):
                        chars.append(ch)
                        rects.append(rect)
            chars.append("\n")
            rects.append(None)
    return "".join(chars), rects


def _content_choices(
    decoders: Mapping[str, Callable[[str], str]] | None,
) -> dict[str, Any]:
    """The content-detected legacy fonts among ``decoders``: font -> ``LegacyMapChoice``.

    Those are the fonts :func:`legacy_font_decoders` chose by what their text reads as,
    not by name, so a span in one may still be genuine English set in the same face.
    """

    if not decoders:
        return {}
    return {
        font: decode.keywords["choice"]
        for font, decode in decoders.items()
        if isinstance(decode, partial) and "choice" in decode.keywords
    }


def _latin_spans(spans: list[dict], content_maps: dict[str, Any]) -> list[bool]:
    """Per span of one line: is it English in a content-detected legacy font, to keep?

    Conversion's own two Latin vetoes, applied as conversion applies them (CodeRabbit on
    likhit#149): the line-level run veto (``font_based._content_legacy_veto_flags``) and
    the span-level word veto (``font_based._reads_as_latin_words``). Without them `The
    pattern is (*%!@#$%^&`, in a face chosen by content, decoded its punctuation to a
    phone number.
    """

    if not content_maps:
        return [False] * len(spans)
    from ..extractors import font_based

    texts = [
        {
            "font": str(span.get("font", "")),
            "text": "".join(c["c"] for c in span.get("chars", ())),
        }
        for span in spans
    ]
    flags = font_based._content_legacy_veto_flags(texts, content_maps)
    return [
        flag
        or (
            item["font"] in content_maps
            and font_based._reads_as_latin_words(item["text"])
        )
        for flag, item in zip(flags, texts)
    ]


#: What a legacy map decodes one key to, one to one and never reordered: the characters
#: a guided value is made of (digits, and the separators numbers are written with).
_LEGACY_IN_ORDER = frozenset("0123456789०१२३४५६७८९-–/.,:।|")


def _legacy_tokens(
    glyphs: list[tuple[str, fitz.Rect]],
) -> list[list[tuple[str, fitz.Rect]]]:
    """A span's glyphs cut into words and single whitespace glyphs."""

    tokens: list[list[tuple[str, fitz.Rect]]] = []
    for glyph, rect in glyphs:
        if glyph.isspace() or not tokens or tokens[-1][0][0].isspace():
            tokens.append([(glyph, rect)])
        else:
            tokens[-1].append((glyph, rect))
    return tokens


def _decode_token(
    token: list[tuple[str, fitz.Rect]],
    font: str,
    decode: Callable[[str], str],
    cache: dict[tuple[str, str], str],
) -> list[tuple[str, fitz.Rect]]:
    """One legacy word decoded WHOLE (so a short i lands after its consonant, `जन्म
    मिति` and not `जन्म िमित`), each output character with the box of the glyph it came
    from where that is known exactly.

    When the word decodes glyph by glyph to the same text, every character keeps its own
    glyph's box. Otherwise the map reordered something: digits and number separators are
    never reordered, so they are matched, in order, to the glyphs that decode to them;
    every other character gets the whole word's box (a box over the word, never a
    smaller one).
    """

    if token[0][0].isspace():
        return token

    def decoded(text: str) -> str:
        if (font, text) not in cache:
            cache[(font, text)] = decode(text)
        return cache[(font, text)]

    whole = decoded("".join(glyph for glyph, _rect in token))
    per = [(decoded(glyph), rect) for glyph, rect in token]
    if "".join(out for out, _rect in per) == whole:
        return [(ch, rect) for out, rect in per for ch in out]
    word = fitz.Rect(token[0][1])
    for _glyph, rect in token[1:]:
        word |= rect
    queue = [
        (out, rect) for out, rect in per if len(out) == 1 and out in _LEGACY_IN_ORDER
    ]
    in_order = [ch for ch in whole if ch in _LEGACY_IN_ORDER]
    exact = [out for out, _rect in queue] == in_order
    result: list[tuple[str, fitz.Rect]] = []
    for ch in whole:
        if exact and ch in _LEGACY_IN_ORDER:
            result.append((ch, queue.pop(0)[1]))
        else:
            result.append((ch, word))
    return result


#: What :func:`legacy_glyph_map` writes for a glyph a reader cannot see: not a digit, not a
#: separator, so no value can be matched through it.
_UNSEEN_GLYPH = "\u2588"


def legacy_font_decoders(doc: fitz.Document) -> dict[str, Callable[[str], str]]:
    """Font name -> likhit's legacy-font decoder, for every legacy font on ``doc``.

    The same two routes conversion takes: a font whose NAME is a legacy Devanagari layout
    (Preeti, Kantipur, PCS Nepali, Himali, ... -- :mod:`likhit.extractors.legacy_maps`),
    and a font with an ordinary name whose span text reads as legacy keystrokes
    (:func:`likhit.extractors.font_based.detect_content_legacy_fonts`) -- the shape of a
    Word file typed in Preeti and printed by LibreOffice without the face installed, where
    the page draws Preeti's keystrokes in a fallback Latin font.
    """

    # Imported here: the extractors are conversion's machinery, heavy to import, and only a
    # document with a legacy page needs them.
    from ..extractors import font_based, legacy_maps

    decoders: dict[str, Callable[[str], str]] = {
        font: partial(font_based.decode_with_legacy_map, choice=choice)
        for font, choice in font_based.detect_content_legacy_fonts(doc).items()
    }
    for page in doc:
        for _xref, _ext, _type, basefont, *_rest in page.get_fonts():
            for name in {basefont, basefont.split("+", 1)[-1]}:
                if name and name not in decoders:
                    converter = legacy_maps.get_converter(name)
                    if converter is not None:
                        decoders[name] = converter
    return decoders


def legacy_glyph_map(
    page: fitz.Page, decoders: Mapping[str, Callable[[str], str]]
) -> tuple[str, list[fitz.Rect | None]]:
    """:func:`page_glyph_map` with every legacy-font glyph decoded to Unicode, in place.

    Legacy spans are decoded word by word with likhit's own maps (:func:`_decode_token`):
    a word that decodes glyph by glyph to the same text keeps every glyph's box; in a
    word the map reorders (a short i before its consonant), digits and number separators
    -- which the maps decode one to one and never reorder (see :data:`PageClass.LEGACY`)
    -- keep their own glyphs' boxes and the other letters get the word's box. So
    Preeti's ``(*%!@#`` is ``९८५१२३``, boxed on those six glyphs, and ``hGd ldlt`` is
    ``जन्म मिति`` for the rules.

    Spans in other fonts are kept as they are, so a page holds both forms of a value: the
    Unicode one where it is typed in Unicode, the legacy encoding (decoded) where it is
    typed in Preeti.

    🛑 **Only what the page's render shows.** This map credits placement
    (``Locator.shown``), so it must only carry ink a reader sees. A span's colour and
    alpha cannot tell: an opaque image or a box drawn later can cover a black glyph, and
    white text is visible on a dark panel. So every non-blank character counts only when
    removing the text layer changes the page's render inside its glyph box
    (:func:`_glyphs_drawn`); otherwise it becomes :data:`_UNSEEN_GLYPH` (render mode 3,
    white on white, covered, or outside the page box).
    """

    text, rects = page_glyph_map(page, decoders=decoders)
    drawn = _glyphs_drawn(page, rects)
    # Overprints are a property of the PRINTED glyphs, so they are found on the raw map:
    # a reordered word's letters share the word's box, and the digits inside it (which
    # keep their own boxes) are not drawn over by them (pr-agent on likhit#149). A
    # decoded box that is no printed glyph's (a word's) is masked when any glyph it
    # spans is overprinted.
    raw_text, raw_rects = page_glyph_map(page)
    overprinted = _overlapped_glyphs(raw_text, raw_rects)
    printed = {_rect_key(r) for r in raw_rects if r is not None}
    # ...and on the DECODED glyphs that keep a printed glyph's own box: the same raw
    # keystrokes in two faces (visible English punctuation, an invisible Preeti copy on
    # the same boxes) are different prints once decoded (pr-agent on likhit#149). Word
    # boxes are left out here, so a reordered word's letters overprint nothing.
    overprinted |= _overlapped_glyphs(
        text,
        [r if r is not None and _rect_key(r) in printed else None for r in rects],
    )
    over_rects = [fitz.Rect(key) for key in overprinted]
    for key in drawn:
        if key in printed:
            if key in overprinted:
                drawn[key] = False
            continue
        box = fitz.Rect(key)
        if any(
            (box & r).get_area() >= OVERPRINT_SHARE * r.get_area() > 0
            for r in over_rects
        ):
            drawn[key] = False
    # A blank draws no ink by definition: it is kept, so words stay apart (labels match
    # across their spaces); every other character must be drawn.
    chars = [
        ch
        if rect is None or ch.isspace() or drawn.get(_rect_key(rect), False)
        else _UNSEEN_GLYPH
        for ch, rect in zip(text, rects)
    ]
    return "".join(chars), rects


#: Share of the smaller of two glyph boxes they must have in common to count as drawn
#: over each other (kerned or italic neighbours touch; overprinted glyphs coincide).
OVERPRINT_SHARE = 0.5


def _overlapped_glyphs(
    text: str, rects: list[fitz.Rect | None]
) -> set[tuple[float, float, float, float]]:
    """Glyph boxes another, DIFFERENT glyph is drawn over.

    The render comparison (:func:`_glyphs_drawn`) strips the whole text layer, so where
    two text operations overlap, the pixels of one are credited to both (CodeRabbit on
    likhit#149): an invisible number laid over visible text would count as drawn. Where
    two glyph boxes share :data:`OVERPRINT_SHARE` of the smaller one and carry different
    characters, neither is evidence of its own ink and both are masked; so is a box that
    carries different characters itself. The same characters at the same place are one
    print drawn twice (double-struck text) and are kept.
    """

    # One printed glyph may decode to several characters on the same box (`|` is `्र`):
    # consecutive characters on one box are one glyph's, and a group's members are those
    # glyphs' strings.
    groups: dict[tuple[float, float, float, float], tuple[fitz.Rect, set[str]]] = {}
    unit, unit_rect = "", None
    for ch, rect in [*zip(text, rects), (" ", None)]:
        if rect is not None and unit_rect is not None and rect == unit_rect:
            unit += ch
            continue
        if unit_rect is not None and unit.strip():
            groups.setdefault(_rect_key(unit_rect), (unit_rect, set()))[1].add(
                unit.strip()
            )
        if rect is None or ch.isspace() or rect.is_empty:
            unit, unit_rect = "", None
        else:
            unit, unit_rect = ch, rect
    cell = 24.0
    buckets: dict[tuple[int, int], list[tuple[float, float, float, float]]] = {}
    for key, (rect, _chars) in groups.items():
        for gx in range(int(rect.x0 // cell), int(rect.x1 // cell) + 1):
            for gy in range(int(rect.y0 // cell), int(rect.y1 // cell) + 1):
                buckets.setdefault((gx, gy), []).append(key)

    def area(rect: fitz.Rect) -> float:
        return max(rect.width, 0.0) * max(rect.height, 0.0)

    # One box carrying two different glyphs (a monospaced face prints them on identical
    # boxes) is no evidence of either's ink (pr-agent on likhit#149).
    out: set[tuple[float, float, float, float]] = {
        key for key, (_rect, chars) in groups.items() if len(chars) > 1
    }
    for members in buckets.values():
        for i, a in enumerate(members):
            ra, ca = groups[a]
            for b in members[i + 1 :]:
                rb, cb = groups[b]
                if ca == cb or (a in out and b in out):
                    continue
                if area(ra & rb) >= OVERPRINT_SHARE * min(area(ra), area(rb)) > 0:
                    out.update((a, b))
    return out


#: Gray levels (0-255) a pixel inside a glyph's box must change by, between the page's
#: render and its render without a text layer, for the glyph to count as drawn. Low, so
#: light-gray ink counts (0.8 gray on white changes its core by ~51); the box is read
#: one pixel in from its edge so a neighbour's anti-aliased edge is not this glyph's ink.
VISIBLE_GLYPH_DIFF = 16


def _rect_key(rect: fitz.Rect) -> tuple[float, float, float, float]:
    return (rect.x0, rect.y0, rect.x1, rect.y1)


def _glyphs_drawn(
    page: fitz.Page, rects: list[fitz.Rect | None]
) -> dict[tuple[float, float, float, float], bool]:
    """For each glyph box: does the page's render show the glyph?

    The page is rendered as it is and again with its whole text layer removed (images and
    line art kept); a glyph is drawn when some pixel inside its box differs by
    :data:`VISIBLE_GLYPH_DIFF` or more in any colour channel (one pixel in from the box's
    edge). Text under an opaque image or box, white text, and
    invisible text (render mode 3) all leave the two renders identical there.
    """

    boxes = {_rect_key(rect): rect for rect in rects if rect is not None}
    if not boxes:
        return {}
    scale = fitz.Matrix(FLATTEN_DPI / 72.0, FLATTEN_DPI / 72.0)

    def render(target: fitz.Page) -> fitz.Pixmap:
        rotation = target.rotation
        target.set_rotation(0)
        try:
            return target.get_pixmap(
                dpi=FLATTEN_DPI, colorspace=fitz.csRGB, alpha=False, annots=False
            )
        finally:
            target.set_rotation(rotation)

    # In colour: red ink on a green panel can share one gray level (pr-agent on
    # likhit#149); any channel changing counts.
    shown = render(page)
    with fitz.open() as scratch:
        scratch.insert_pdf(page.parent, from_page=page.number, to_page=page.number)
        bare = scratch[0]
        _strip_text_layer(bare)
        hidden = render(bare)
    seen, bare_px = shown.samples, hidden.samples
    stride, n, origin = shown.stride, shown.n, fitz.IRect(shown.irect)
    drawn: dict[tuple[float, float, float, float], bool] = {}
    for key, rect in boxes.items():
        area = fitz.IRect((rect * scale).round())
        if area.width > 2 and area.height > 2:
            area = fitz.IRect(area.x0 + 1, area.y0 + 1, area.x1 - 1, area.y1 - 1)
        area &= shown.irect
        area &= hidden.irect
        rows = (
            (
                (y - origin.y0) * stride + (area.x0 - origin.x0) * n,
                (y - origin.y0) * stride + (area.x1 - origin.x0) * n,
            )
            for y in range(area.y0, area.y1)
        )
        drawn[key] = not area.is_empty and any(
            abs(a - b) >= VISIBLE_GLYPH_DIFF
            for start, end in rows
            for a, b in zip(seen[start:end], bare_px[start:end])
        )
    return drawn


def _merge_rects(rects: list[fitz.Rect]) -> list[fitz.Rect]:
    """Union runs of rectangles that share a line, so one value is one annotation.

    Purely a reduction in annotation count -- the union of a contiguous run of glyph boxes on
    one line is the run's own bounding box, so this covers exactly what the individual boxes
    did. Values that wrap keep one rectangle per line.
    """

    merged: list[fitz.Rect] = []
    for rect in rects:
        if merged and abs(merged[-1].y0 - rect.y0) < 1.0 and rect.x0 >= merged[-1].x0:
            merged[-1] |= rect
        else:
            merged.append(fitz.Rect(rect))
    return merged


#: Removal passes over one Unicode page: the rules' hits, then the hits that removal
#: exposes (a second value on the next line that now sits right after the label:
#: `ना.प्र.नं. ११११११,` ⏎ `२२२२२२`). The same three rounds JawafdehiAPI's residue
#: rasteriser runs on the same shape (``residue_raster.KNOWN_VALUE_ROUNDS``): the split
#: line needs two, a list of three one more.
EXPOSED_VALUE_ROUNDS = 3


#: The keys that hold a second, invisible copy of text: replacement text, an alternate
#: description, an abbreviation's expansion.
_HIDDEN_TEXT_KEYS = (b"ActualText", b"Alt", b"E")


def _pdf_name(name: bytes) -> bytes:
    """A pattern for ``name`` that also matches it spelled with ``#xx`` escapes."""

    return b"".join(b"(?:%c|#(?i:%02x))" % (char, char) for char in name)


#: One of those keys with a string value, read bluntly: also inside a shown string or an
#: inline image. The remover parses; the check (:func:`_verify_hidden_text`) uses this, so
#: a stream the remover misreads refuses the document.
_HIDDEN_TEXT = re.compile(
    rb"/(?:"
    + b"|".join(map(_pdf_name, _HIDDEN_TEXT_KEYS))
    + rb")(?:\s|%[^\r\n]*[\r\n])*(?:\(|<(?!<))"
)

_PDF_TOKEN = re.compile(
    rb"(?P<space>\s+|%[^\r\n]*)|(?P<open><<)|(?P<close>>>)|(?P<hex><[^>]*>)|(?P<paren>\()"
    rb"|(?P<name>/[^\s()<>\[\]{}/%]*)|(?P<ref>\d+\s+\d+\s+R\b)"
    rb"|(?P<word>[^\s()<>\[\]{}/%]+)|(?P<other>.)",
    re.DOTALL,
)
_STRING_PART = re.compile(rb"\\.|[()]", re.DOTALL)
_INLINE_IMAGE_END = re.compile(rb"\sEI(?=\s|\Z)")


def _drop_hidden_text(
    source: bytes, is_string: Callable[[int], bool] = lambda xref: False
) -> tuple[bytes, int]:
    """Remove every hidden-text entry from PDF syntax; returns the rest and the count.

    Only a dictionary key with a string value counts, so a shown string that contains
    ``/Alt`` and a font whose glyph is named ``/E`` are left alone. ``is_string`` says
    whether an indirect reference leads to a string.
    """

    kept: list[bytes] = []
    copied = position = depth = removed = 0
    key_start: int | None = None
    while position < len(source):
        match = _PDF_TOKEN.match(source, position)
        assert match is not None  # `other` takes any byte
        kind, start, position = match.lastgroup, position, match.end()
        if kind == "space":
            continue
        if kind == "paren":
            level = 1
            while level:
                part = _STRING_PART.search(source, position)
                if part is None:
                    position = len(source)
                    break
                position = part.end()
                level += {b"(": 1, b")": -1}.get(part[0], 0)
        elif kind == "word" and match[0] == b"ID" and not depth:
            end = _INLINE_IMAGE_END.search(source, position)
            position = end.end() if end else len(source)
        if key_start is not None:
            if kind in ("paren", "hex") or (
                kind == "ref" and is_string(int(match[0].split()[0]))
            ):
                kept.append(source[copied:key_start])
                copied = position
                removed += 1
            key_start = None
            if kind == "name":
                continue  # the value of a key, never a key itself
        if kind == "open":
            depth += 1
        elif kind == "close":
            depth = max(0, depth - 1)
        elif kind == "name" and depth:
            name = re.sub(
                rb"#([0-9A-Fa-f]{2})", lambda m: bytes([int(m[1], 16)]), match[0]
            )
            if name[1:] in _HIDDEN_TEXT_KEYS:
                key_start = start
    kept.append(source[copied:])
    return b"".join(kept), removed


def _strip_stream(doc: fitz.Document, xref: int) -> int:
    source = doc.xref_stream(xref) or b""
    if not _HIDDEN_TEXT.search(source):
        return 0
    cleaned, removed = _drop_hidden_text(source)
    if removed:
        doc.update_stream(xref, cleaned)
    return removed


def _strip_page_hidden_text(page: fitz.Page) -> int:
    """Remove hidden text from a page's contents and the form XObjects it uses.

    ``apply_redactions`` deletes glyphs and can leave their ``ActualText``, which MuPDF then
    reads as if it were still on the page.
    """

    doc = page.parent
    removed = 0
    # Joined, because an entry may be split over two streams; a new stream, because the old
    # one can be shared with another page.
    source = page.read_contents()
    if _HIDDEN_TEXT.search(source):
        cleaned, removed = _drop_hidden_text(source)
        if removed:
            xref = doc.get_new_xref()
            doc.update_object(xref, "<<>>")
            doc.update_stream(xref, cleaned)
            page.set_contents(xref)
    return removed + sum(
        _strip_stream(doc, xref) for xref in {row[0] for row in page.get_xobjects()}
    )


def _strip_hidden_text(doc: fitz.Document) -> int:
    """Remove hidden text everywhere: pages, forms, property lists, the structure tree.

    ponytail: a Type 3 glyph procedure with hidden text is not cleaned, only refused by
    :func:`_verify_hidden_text`; clean those streams too if such a file ever turns up.
    """

    def is_string(xref: int) -> bool:
        value = doc.xref_object(xref, compressed=True).lstrip()
        return value.startswith("(") or (
            value.startswith("<") and not value.startswith("<<")
        )

    removed = sum(_strip_page_hidden_text(page) for page in doc)
    encrypt = doc.xref_get_key(-1, "Encrypt")[1].split()[0]
    for xref in range(1, doc.xref_length()):
        if str(xref) == encrypt:
            continue  # its /E is key material, and the save drops it
        source = doc.xref_object(xref, compressed=True, ascii=True).encode()
        cleaned, count = _drop_hidden_text(source, is_string)
        if count:
            doc.update_object(xref, cleaned.decode())
            removed += count
        if doc.xref_is_stream(xref) and (
            doc.xref_get_key(xref, "Subtype")[1] == "/Form"
            or doc.xref_get_key(xref, "PatternType")[0] != "null"
        ):
            removed += _strip_stream(doc, xref)
    return removed


def _verify_hidden_text(doc: fitz.Document) -> None:
    """Refuse a written file in which any object or stream still holds hidden text."""

    objects = {
        xref: doc.xref_object(xref, compressed=True, ascii=True).encode()
        for xref in range(1, doc.xref_length())
    }
    # Compressed binary, where the pattern could only match by accident.
    fonts = {
        int(number)
        for source in objects.values()
        for number in re.findall(rb"/FontFile[23]?\s*(\d+)", source)
    }
    for xref, source in objects.items():
        found = _drop_hidden_text(source, lambda _xref: False)[1]
        if not found and doc.xref_is_stream(xref) and xref not in fonts:
            if doc.xref_get_key(xref, "Subtype")[1] != "/Image":
                found = bool(_HIDDEN_TEXT.search(doc.xref_stream(xref) or b""))
        if found:
            raise ValueError(
                f"verification failed: object {xref} still carries hidden text "
                "(ActualText, Alt or E) after redaction"
            )


def _redact_page(
    page: fitz.Page,
    mode: RedactionMode,
    report: PdfRedactionReport,
    extra: list[fitz.Rect] | None = None,
) -> int:
    """Redact one Unicode page. Returns the number of values removed.

    🛑 **Every character of every value must carry a rectangle, or the page refuses.** A span
    the detector found but the geometry cannot place is a value this module would leave in the
    file while reporting it as removed, which is the one outcome worse than refusing.

    ``extra`` are boxes for guided values (see :mod:`likhit.privacy.pdf_ocr`) that were placed
    on this page's glyph map; they are burned in the same ``apply_redactions`` call.

    The page is then read again, and what the rules find only now -- a value split over
    two lines, exposed once the first is gone -- is removed too, up to
    :data:`EXPOSED_VALUE_ROUNDS` passes in all. Otherwise :func:`_verify` finds it on the
    output and refuses the document (the caller's fallback was to rasterise the page, and
    a rasterised page must then have every transcript value read back by OCR).
    """

    removed = 0
    pending = list(extra or ())
    for round_number in range(EXPOSED_VALUE_ROUNDS):
        text, rects = page_glyph_map(page)
        targets = _targets(text, mode, report.counters)
        if not targets and not pending:
            # Hidden text can shadow the glyphs; without it the page may read differently.
            if _strip_page_hidden_text(page):
                continue
            break
        surface = "page" if round_number == 0 else "page_exposed"
        to_redact: list[fitz.Rect] = []
        for target in targets:
            # 🛑 **The synthetic line separator is not an unplaceable glyph.**
            # `page_glyph_map` inserts `"\n"` with a `None` rect between lines; it is in
            # the text so the patterns can see line structure, and it has no glyph *by
            # construction*. Counting it as a character this pass "could not place"
            # refused any value that wrapped -- which the same module's docstring
            # advertises as supported -- and refused the whole **document** for it. An
            # English date makes that routine rather than exotic: `Date of Birth: 27
            # August 1979` carries two mandatory spaces, so any column break inside it
            # tripped the guard.
            #
            # The guard itself is unchanged in substance: every character that *does*
            # have a glyph must carry a rectangle, or the value is one this pass would
            # report as removed while leaving it in the file.
            span: list[fitz.Rect] = []
            unplaceable = 0
            for index in range(target.start, target.end):
                rect = rects[index]
                if rect is not None:
                    span.append(rect)
                elif text[index] != "\n":
                    unplaceable += 1
            if unplaceable:
                raise ValueError(
                    f"page {page.number + 1}: {unplaceable} of "
                    f"{target.end - target.start} characters of a {target.kind} value "
                    "have no glyph rectangle; refusing rather than reporting a value as "
                    "removed that this pass could not place"
                )
            to_redact.extend(_merge_rects(span))
            report.span_shapes.append(
                {
                    "surface": surface,
                    "page": page.number + 1,
                    "kind": target.kind,
                    "value_chars_removed": target.end - target.start,
                    "value_digit_count": target.digit_count,
                    "value_had_separators": target.had_separators,
                }
            )

        to_redact.extend(pending)
        pending = []
        # 🛑 Every annotation first, then ONE apply_redactions per pass. Applying per
        # annotation is the documented performance trap and the usual cause of a loop
        # that redacts only its last iteration.
        for rect in to_redact:
            page.add_redact_annot(rect, fill=REDACTION_FILL)
        page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_PIXELS)
        _strip_page_hidden_text(page)
        report.rects_applied += len(to_redact)
        removed += len(targets)
    return removed


def _scrub_document_metadata(doc: fitz.Document) -> None:
    """Remove the PII that never appears on a page: metadata, XMP, embedded files."""

    doc.set_metadata({})
    doc.del_xml_metadata()
    for name in reversed(doc.embfile_names()):
        doc.embfile_del(name)


def _annotation_text(annot: fitz.Annot) -> str:
    """The free text a reader can get out of one annotation.

    ``content`` is the note body and ``subject`` its one-line heading; both are typed by
    whoever made the annotation and both are where a phone number ends up. ``title`` is
    **not** read: PyMuPDF puts the annotation's author there, and an author is a name -- the
    one class no tier removes (see :mod:`likhit.privacy.modes`). Reading it would find
    nothing this package would act on and would put a name through the detectors.
    """

    info = annot.info or {}
    return "\n".join(str(info.get(key) or "") for key in ("content", "subject"))


def _sweep_outside_content(
    doc: fitz.Document, mode: RedactionMode, report: PdfRedactionReport
) -> None:
    """Rule 3, for the three surfaces that hold *text* rather than document properties.

    Annotations, form-field values and bookmark titles are not in any page's content stream,
    so :func:`_redact_page` cannot see them and ``apply_redactions`` does not touch them. A
    sticky note reading "call him on 98XXXXXXXX" survives a redaction that removed the same
    number from the page beneath it. NSA's *Redacting with Confidence* makes verifying that
    comments are gone a step of its own, which is the shape of a mistake people keep making.

    🛑 **An annotation carrying a value is deleted whole, not rewritten.** Rewriting
    ``content`` leaves the annotation's *appearance stream* -- the pre-rendered picture of
    itself that a viewer draws -- holding the old text until something regenerates it, and
    whether ``Annot.update()`` can regenerate it depends on the annotation's type. Deleting
    takes the appearance with it and asks no questions. The cost is that an innocuous
    sentence wrapped around a phone number goes too; the journal records that it happened,
    and an annotation is commentary layered onto the record rather than the record.

    ⚠️ **Field values and bookmark titles are redacted in place instead, because neither has
    an appearance this module would be guessing about:** a widget's is regenerated by
    ``update()`` on every supported field type, and a bookmark has none -- it is a string in
    the outline tree. They also carry structure worth keeping, where a note does not: a
    cleared form field is still a form, and a redacted bookmark still navigates.
    """

    for page in doc:
        # Collected first, deleted second: `delete_annot` relinks the annotation chain it is
        # iterating, so deleting mid-walk silently skips whatever followed the deleted one.
        doomed = []
        for annot in page.annots():
            targets = _targets(_annotation_text(annot), mode, Counter())
            if targets:
                doomed.append((annot, targets))
        for annot, targets in doomed:
            for target in targets:
                report.counters["annotation_targeted"] += 1
                report.span_shapes.append(
                    {
                        "surface": "annotation",
                        "page": page.number + 1,
                        "kind": target.kind,
                        "value_chars_removed": target.end - target.start,
                        "value_digit_count": target.digit_count,
                        "value_had_separators": target.had_separators,
                    }
                )
            page.delete_annot(annot)
            report.annotations_deleted += 1
            report.outside_content_removed += len(targets)

        for widget in page.widgets() or ():
            value = widget.field_value
            if not isinstance(value, str) or not value:
                continue
            result = redact_text(value, mode=mode)
            if not result.changed:
                continue
            widget.field_value = result.text
            widget.update()
            report.counters["form_field_targeted"] += len(result.journal)
            report.outside_content_removed += len(result.journal)
            for row in result.journal:
                report.span_shapes.append(
                    {"surface": "form_field", "page": page.number + 1, **row}
                )

    toc = doc.get_toc(simple=True)
    rewritten, removed_in_toc = [], 0
    for level, title, target_page in toc:
        result = redact_text(title or "", mode=mode)
        removed_in_toc += len(result.journal)
        for row in result.journal:
            report.span_shapes.append({"surface": "bookmark", "page": None, **row})
        rewritten.append([level, result.text, target_page])
    if removed_in_toc:
        doc.set_toc(rewritten)
        report.counters["bookmark_targeted"] += removed_in_toc
        report.outside_content_removed += removed_in_toc


def _verify_outside_content(doc: fitz.Document, mode: RedactionMode) -> None:
    """Re-read the three text surfaces of the written file and refuse on any survivor.

    The page check next to this one reads the content stream and would pass a document whose
    every removed number is still sitting in a bookmark. Checking the surfaces a pass writes
    to is the only way its own failure becomes visible: ``Widget.update()`` can decline to
    take a value, and ``set_toc`` can decline a tree, and neither raises where the caller is
    looking.

    ⚠️ Every page is checked here, not just the redactable ones. A page's *class* describes
    its glyph layer; an annotation is a string hanging off the page object and is equally
    readable whatever the page beneath it is made of.
    """

    for page in doc:
        for annot in page.annots():
            if _targets(_annotation_text(annot), mode, Counter()):
                raise ValueError(
                    f"verification failed: an annotation on page {page.number + 1} still "
                    "carries a value in the removal set after redaction"
                )
        for widget in page.widgets() or ():
            value = widget.field_value
            if isinstance(value, str) and _targets(value, mode, Counter()):
                raise ValueError(
                    f"verification failed: form field {widget.field_name!r} on page "
                    f"{page.number + 1} still carries a value in the removal set"
                )
    for _level, title, _page in doc.get_toc(simple=True):
        if _targets(title or "", mode, Counter()):
            raise ValueError(
                "verification failed: a bookmark title still carries a value in the "
                "removal set after redaction"
            )


def _verify(
    data: bytes,
    mode: RedactionMode,
    checked_pages: frozenset[int],
    raster_pages: frozenset[int] = frozenset(),
) -> None:
    """Re-read the written bytes and refuse if anything in the removal set survived.

    :mod:`likhit.privacy.tree`'s rule 4, at document grain: a pass that disagrees with itself
    about what it just wrote has not redacted the document, and the only honest place to find
    that out is the output.

    🛑 **``checked_pages`` is passed in rather than recomputed, and that is the whole point of
    this signature.** An earlier version re-classified each page of the output and skipped any
    that was no longer :data:`PageClass.UNICODE`. That is unsound, because **redaction itself
    can change a page's class**: Devanagari digits ``०-९`` are U+0966--U+096F, inside the
    ``[ऀ-ॿ]`` class, so removing them lowers the Devanagari count *and* the total, and a page
    just above :data:`UNICODE_DEVANAGARI_RATIO` can fall below it purely by being redacted.
    Measured on a constructed page: ratio 0.257 before, **0.103 after**. The page would then
    be skipped by the one check whose job is to catch a partial redaction -- and a partial
    redaction is exactly when its class is most likely to have shifted.

    So the set of pages to verify is decided on the **input**, where the class means what it
    says, and carried here.
    """

    with fitz.open(stream=data, filetype="pdf") as doc:
        for page in doc:
            if page.number in raster_pages:
                # A scan or flattened page keeps NO text layer: whatever a scanner's OCR
                # wrote there was never checked by anyone, so none of it may survive.
                if page_glyph_map(page)[0].strip():
                    raise ValueError(
                        f"verification failed: page {page.number + 1} was redacted as an "
                        "image but still carries a text layer"
                    )
                continue
            if page.number not in checked_pages:
                continue
            # The same extraction the redaction ran against, not `get_text()`: verifying
            # against a different extraction than the one that located the values would
            # leave a gap exactly the size of the difference between them.
            residue = _targets(page_glyph_map(page)[0], mode, Counter())
            if residue:
                kinds = sorted({target.kind for target in residue})
                raise ValueError(
                    f"verification failed: {len(residue)} value(s) of kind {kinds} remain on "
                    f"page {page.number + 1} after redaction"
                )
        _verify_outside_content(doc, mode)
        _verify_hidden_text(doc)


def _unrotated_rect(page: fitz.Page) -> fitz.Rect:
    """The whole page in the coordinates PyMuPDF's drawing and redaction calls use.

    🛑 Not ``page.rect``: on a page with ``/Rotate 90`` or ``270`` that is the *displayed*
    shape (width and height swapped), while annotations, ``insert_image``, and
    ``get_image_rects`` work in the unrotated space. A whole-page redaction drawn with
    ``page.rect`` on a rotated landscape page missed its far corner, leaving text there.
    """

    return fitz.Rect(0, 0, page.cropbox.width, page.cropbox.height)


def _is_image_page(page: fitz.Page) -> bool:
    """Is most of this page one raster -- a scan, whatever its text layer claims?

    A scanner's own OCR layer (invisible Latin text over the image) makes a scan classify
    :data:`PageClass.LEGACY` or even :data:`PageClass.UNICODE`; the page is still a picture,
    and the picture is what a reader sees, so the picture is what must be redacted.
    """

    whole = _unrotated_rect(page)
    if whole.is_empty:
        return False
    # get_image_info, not get_images: it also lists INLINE images (BI ... EI), which a
    # scanner may use for the whole page.
    rects = [fitz.Rect(info["bbox"]) & whole for info in page.get_image_info()]
    rects = [r for r in rects if not r.is_empty]
    if not rects:
        return False
    # The UNION of the image areas, on a coarse grid: two coincident 30% images are 30%,
    # not 60%, while disjoint tiles of one scan still add up.
    steps = 64
    dx, dy = whole.width / steps, whole.height / steps
    covered = sum(
        any(
            r.contains(fitz.Point(whole.x0 + (i + 0.5) * dx, whole.y0 + (j + 0.5) * dy))
            for r in rects
        )
        for i in range(steps)
        for j in range(steps)
    )
    return covered >= IMAGE_PAGE_COVERAGE * steps * steps


def _record_targets(
    loc: pdf_ocr.Locator,
    page: fitz.Page,
    mode: RedactionMode,
    report: PdfRedactionReport,
    surface: str,
    seen: list[tuple[int, str, str, list[fitz.Rect]]] | None = None,
) -> list[fitz.Rect]:
    """Boxes for every rule hit on a locator's text, journalled like a glyph-page hit.

    ``seen`` is shared between the locators of one page: a hit of the same kind over a
    box another LOCATOR already journalled (the glyph layer and OCR agreeing) is burned
    but not counted again. Hits of one locator are never merged -- two nearby values
    whose padded boxes touch are two values.
    """

    boxes: list[fitz.Rect] = []
    mine: list[tuple[int, str, str, list[fitz.Rect]]] = []
    for target in _targets(loc.text, mode, report.counters):
        rects = pdf_ocr.span_rects(loc, target.start, target.end)
        boxes += rects
        if seen is not None:
            # One entry per HIT (all its rects): a wrapped hit is one value.
            # Matched on the VALUE as well as the place: padded boxes of two different
            # nearby values can overlap, and overlap alone merged them into one.
            key = pdf_ocr.match_key(loc.text[target.start : target.end])
            mine.append((id(loc), target.kind, key, rects))
            # One-to-one: the first unclaimed hit of another locator that this one
            # overlaps is the same value; it is claimed (removed) so it cannot also
            # stand for a second, nearby value of this locator.
            match = next(
                (
                    n
                    for n, (owner, kind, other_key, others) in enumerate(seen)
                    if owner != id(loc)
                    and kind == target.kind
                    and other_key == key
                    and any(not (r & o).is_empty for r in rects for o in others)
                ),
                None,
            )
            if match is not None:
                del seen[match]
                continue
        report.values_removed += 1
        report.span_shapes.append(
            {
                "surface": surface,
                "page": page.number + 1,
                "kind": target.kind,
                "value_chars_removed": target.end - target.start,
                "value_digit_count": target.digit_count,
                "value_had_separators": target.had_separators,
            }
        )
    if seen is not None:
        seen += mine
    return boxes


def _record_guided(
    placement: pdf_ocr.GuidedPlacement, page: fitz.Page, report: PdfRedactionReport
) -> None:
    report.guided_placed += placement.placed
    report.guided_values += placement.placed + len(placement.unplaced)
    for kind, shape in placement.unplaced:
        report.unplaced.append({"page": page.number + 1, "kind": kind, "shape": shape})


class _Guidance:
    """The transcript's removed values, and where each must be found.

    A ``{page: text}`` transcript (one with likhit page anchors) is checked PAGE BY PAGE:
    a value is placed only on the page it belongs to.

    A ``str`` transcript has no anchors -- production's transcripts do not -- so a value
    may be anywhere. Every page is searched for every value (exact matches only, and
    without the second read), and the counts are summed across pages: two pages are two
    physical occurrences. What is still short after that is looked for once more by
    :meth:`settle`, with the second read of every rasterised page's ORIGINAL, and only
    what that misses is unplaced. Vector pages are not flattened for a missing value here, as the
    page-by-page path does: a value absent from a page is the normal case.
    """

    def __init__(
        self,
        transcript: Mapping[int, str] | str,
        mode: RedactionMode,
        *,
        keep_reads: bool = False,
    ) -> None:
        self.mode = mode
        self.keep_reads = keep_reads
        self.document = isinstance(transcript, str)
        self.pages: Mapping[int, str] = (
            {} if isinstance(transcript, str) else transcript
        )
        self.values: list[tuple[str, str]] = (
            pdf_ocr.transcript_removed_values(transcript, mode)
            if isinstance(transcript, str)
            else []
        )
        self.found: dict[int, pdf_ocr.GuidedPlacement] = {}
        #: Every unplaced occurrence: ``(0-based page or None, kind, value, may_fall_back)``
        #: -- ``may_fall_back`` is False for a value whose page is BLANK (a transcript
        #: that is not this PDF's). For ``redact_pdf(unplaced_fallback=...)`` only.
        self.missing: list[tuple[int | None, str, str, bool]] = []
        #: OCR reads of each page's ORIGINAL render taken on the way, reused by the
        #: fallback instead of reading the page again. Kept only when a fallback is
        #: selected (``keep_reads``): otherwise nothing reads them.
        self.reads: dict[int, list[pdf_ocr.Locator]] = {}
        self._page_values: dict[int, list[tuple[str, str]]] = {}
        #: Document-level guidance: occurrences placed per match key (after `settle`).
        self.placed: Counter[str] = Counter()

    def values_for(self, number: int) -> list[tuple[str, str]]:
        if self.document:
            return self.values
        if number not in self._page_values:
            text = self.pages.get(number + 1)
            self._page_values[number] = (
                pdf_ocr.transcript_removed_values(text, self.mode) if text else []
            )
        return self._page_values[number]

    def keep(self, number: int, loc: pdf_ocr.Locator) -> None:
        if self.keep_reads:
            self.reads.setdefault(number, []).append(loc)

    def all_values(self, pages: int) -> list[tuple[str, str]]:
        """Every distinct guided ``(kind, value)`` of the document. Not one per match key:
        two list forms with the same digits (`111; 222` / `1112; 22`) have different
        members, and the residue pass must look for every one of them."""

        found = (
            self.values
            if self.document
            else [kv for n in range(pages) for kv in self.values_for(n)]
        )
        return list(dict.fromkeys(found))

    def locate(
        self, page: fitz.Page, locators: list[pdf_ocr.Locator], *, second_read: bool
    ) -> pdf_ocr.GuidedPlacement:
        guided = self.values_for(page.number)
        if not guided:
            return pdf_ocr.GuidedPlacement([], 0, [])
        if self.document:
            return pdf_ocr.place_guided_values(
                guided, locators, approximate_boxes=False
            )
        return pdf_ocr.place_guided_values(
            guided, locators, _second_read(page) if second_read else None
        )

    def record(
        self,
        page: fitz.Page,
        placement: pdf_ocr.GuidedPlacement,
        report: PdfRedactionReport,
    ) -> None:
        if self.document:
            self.found[page.number] = placement
        else:
            _record_guided(placement, page, report)
            self.missing += [
                (page.number, kind, value, True) for kind, value in placement.missing
            ]

    def blank(self, page: fitz.Page, report: PdfRedactionReport) -> None:
        # Page by page, a blank page cannot show its transcript's values, so the transcript
        # is not this PDF's: every one is unplaced. Document-level, they are elsewhere.
        if not self.document:
            placement = pdf_ocr.unplaced_all(self.values_for(page.number))
            _record_guided(placement, page, report)
            # Never fallen back on: a blank page showing values means a wrong transcript.
            self.missing += [
                (page.number, kind, value, False) for kind, value in placement.missing
            ]

    def settle(
        self,
        doc: fitz.Document,
        source: Path,
        raster_pages: set[int],
        report: PdfRedactionReport,
    ) -> None:
        if not self.document or not self.values:
            return
        needs = pdf_ocr.GuidedNeeds.of(self.values)
        per_page: dict[int, pdf_ocr.GuidedRead] = {
            n: pdf_ocr.GuidedRead(
                Counter(placement.whole_by_key),
                Counter(placement.part_supply),
                list(placement.prints),
            )
            for n, placement in self.found.items()
        }

        def allocate() -> Counter[str]:
            # Pages are different physical occurrences: their counts add up.
            whole: Counter[str] = Counter()
            supply: Counter[str] = Counter()
            for seen in per_page.values():
                whole.update(seen.whole)
                supply.update(seen.supply)
            return needs.allocate(whole, supply)

        used = allocate()
        pending = needs.pending(used)
        if pending and raster_pages:
            # 🛑 The second read is of the ORIGINAL page, not the burned one. A scan's
            # Unicode overlay boxes a value the first OCR read missed: it is burned, but
            # uncredited, and re-reading the burned page could never find it -- a
            # correctly redacted document would refuse. Reading the original instead
            # sees what pass 1 burned as well, so per page the count is the BEST of the
            # two reads, never their sum (GuidedNeeds.combine, as in
            # place_guided_values).
            with fitz.open(source) as original:
                reads = {n: _second_read(original[n])() for n in sorted(raster_pages)}
            for n, loc in reads.items():
                self.keep(n, loc)
            boxes: dict[int, list[fitz.Rect]] = {n: [] for n in reads}
            for n, loc in reads.items():
                again = needs.read(loc, needs.second_read_keys(pending), boxes[n])
                first = per_page.get(n)
                per_page[n] = needs.combine(
                    [again] if first is None else [first, again]
                )
            used = allocate()
            for key in needs.pending(used):
                for n, loc in reads.items():
                    for needle in needs.needles(key):
                        for s, e in pdf_ocr.locate_value(loc, needle, approximate=True):
                            boxes[n] += pdf_ocr.span_rects(loc, s, e)
            for n, page_boxes in boxes.items():
                _burn(doc[n], page_boxes)
                report.rects_applied += len(page_boxes)
        self.placed = Counter(used)
        for key, n_needed in needs.needed.items():
            report.guided_values += n_needed
            report.guided_placed += used[key]
            kind, value = needs.sample[key]
            report.unplaced += [
                {"page": None, "kind": kind, "shape": pdf_ocr._shape(value)}
            ] * (n_needed - used[key])
            self.missing += [(None, kind, value, True)] * (n_needed - used[key])


def _second_read(page: fitz.Page) -> Callable[[], pdf_ocr.Locator]:
    return lambda: pdf_ocr.ocr_char_locator(
        page, dpi=pdf_ocr.OCR_SECOND_READ_DPI, lang="nep", psm="6"
    )


def _strip_text_layer(page: fitz.Page) -> None:
    """Delete every glyph on the page and nothing else (images and line art stay)."""

    page.add_redact_annot(_unrotated_rect(page))
    page.apply_redactions(
        images=fitz.PDF_REDACT_IMAGE_NONE,
        graphics=fitz.PDF_REDACT_LINE_ART_NONE,
        text=fitz.PDF_REDACT_TEXT_REMOVE,
    )


def _burn(page: fitz.Page, boxes: list[fitz.Rect]) -> None:
    for rect in boxes:
        page.add_redact_annot(rect, fill=REDACTION_FILL)
    if boxes:
        page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_PIXELS)


def _redact_image_page(
    page: fitz.Page,
    page_class: PageClass,
    mode: RedactionMode,
    report: PdfRedactionReport,
    guidance: _Guidance,
) -> None:
    """A scan: locate by OCR (plus the glyph map if it is Unicode), burn into the pixels,
    then delete the page's whole text layer -- a junk OCR layer carries digits too."""

    locators = [pdf_ocr.ocr_char_locator(page)]
    if page_class is PageClass.UNICODE:
        text, rects = page_glyph_map(page)
        locators.append(pdf_ocr.Locator(text, rects, ocr=False))
    boxes: list[fitz.Rect] = []
    seen: list[tuple[int, str, str, list[fitz.Rect]]] = []
    for loc in locators:
        boxes += _record_targets(loc, page, mode, report, "page", seen)
    placement = guidance.locate(page, locators, second_read=True)
    boxes += placement.boxes
    guidance.record(page, placement, report)
    guidance.keep(page.number, locators[0])
    _strip_text_layer(page)
    if page_glyph_map(page)[0].strip():
        # 🛑 The strip deletes only glyphs inside the page box: one straddling its edge
        # survives (as on flattened pages, measured on converted court orders), and
        # `_verify` then refused the whole document ("redacted as an image but still
        # carries a text layer"). The page is a picture anyway: replace it by a burned
        # render of what a reader sees, with NO text layer at all.
        _replace_with_image(page, _burned_render(page, boxes))
        report.text_layer_rasterised_pages.append(page.number + 1)
    else:
        _burn(page, boxes)
    report.rects_applied += len(boxes)
    report.pages_changed += 1


def _flatten_page(
    page: fitz.Page,
    mode: RedactionMode,
    report: PdfRedactionReport,
    guidance: _Guidance,
    legacy: Mapping[str, Callable[[str], str]] | None = None,
) -> None:
    """A vector page whose text cannot be trusted (legacy font, or a Unicode layer missing
    values the transcript has): replace the page by a burned render of itself.

    ``legacy`` (font -> decoder, :func:`legacy_font_decoders`) is given for a legacy-font
    page: its glyphs, decoded in place (:func:`legacy_glyph_map`), are read beside the
    OCR read. OCR cannot read a Preeti page drawn in a fallback Latin font (it sees
    ``(*%!@#``, not ``९८५१२३``), while the decoded glyphs carry every value with its
    exact box. Their rule hits are burned, and their exact matches credit guided values
    (the glyphs are the page's visible ink, so they are ``shown``).
    """

    loc = pdf_ocr.ocr_char_locator(page)
    locators = [loc]
    if legacy:
        text, rects = legacy_glyph_map(page, legacy)
        if any(rect is not None for rect in rects):
            locators.append(pdf_ocr.Locator(text, rects, ocr=False, shown=True))
            report.legacy_glyph_pages.append(page.number + 1)
    boxes: list[fitz.Rect] = []
    seen: list[tuple[int, str, str, list[fitz.Rect]]] = []
    for one in locators:
        boxes += _record_targets(one, page, mode, report, "page", seen)
    placement = guidance.locate(page, locators, second_read=True)
    boxes += placement.boxes
    guidance.record(page, placement, report)
    for one in locators:
        guidance.keep(page.number, one)
    # 🛑 Not a whole-page redaction annotation, as before: it leaves a glyph that only
    # straddles the page edge (measured on converted court orders: one character
    # touching the page box, not inside it), and `_verify` then refused the whole
    # document as "redacted as an image but still carries a text layer".
    _replace_with_image(page, _burned_render(page, boxes))
    report.rects_applied += len(boxes)
    report.pages_changed += 1


def _burned_render(page: fitz.Page, boxes: list[fitz.Rect]) -> bytes:
    """A gray :data:`FLATTEN_DPI` PNG of the page as a reader sees it, ``boxes`` black.

    Rendered UNROTATED (to be inserted upright), so /Rotate keeps doing the turning and the
    boxes (already in unrotated space) need no turning. The earlier way -- render the
    rotated view, insert it counter-rotated -- clipped 90/270 pages, and after
    rewrite_images striped the image of 180/270 pages (measured, PyMuPDF 1.26).
    """

    rotation = page.rotation
    page.set_rotation(0)
    try:
        # annots=False: an annotation's text is not in the OCR read, so baking it into the
        # pixels could publish a value nothing checked; the structured sweep removes it.
        render = page.get_pixmap(dpi=FLATTEN_DPI, colorspace=fitz.csGRAY, annots=False)
    finally:
        page.set_rotation(rotation)
    to_render = fitz.Matrix(FLATTEN_DPI / 72.0, FLATTEN_DPI / 72.0)
    for rect in boxes:
        area = fitz.IRect((rect * to_render).round()) & render.irect
        if not area.is_empty:
            render.set_rect(area, (0,))
    return render.tobytes("png")


def _replace_with_image(page: fitz.Page, png: bytes) -> None:
    """Make ``png`` the page's ONLY content: no text layer survives, wherever it was.

    Not a whole-page redaction: that leaves glyphs outside the page box and inside form
    XObjects it does not rewrite. The page gets a new, empty content stream (not the old
    one emptied: a content stream can be shared with another page) and empty resources,
    so nothing the old content drew -- or could draw -- is left on the page.
    """

    doc = page.parent
    xref = doc.get_new_xref()
    doc.update_object(xref, "<<>>")
    doc.update_stream(xref, b" ")
    doc.xref_set_key(page.xref, "Contents", f"{xref} 0 R")
    doc.xref_set_key(page.xref, "Resources", "<<>>")
    page.insert_image(_unrotated_rect(page), stream=png)


#: Values of ``redact_pdf(unplaced_fallback=...)``.
UNPLACED_FALLBACKS = ("line", "page")

#: What a withheld page says, in Nepali and English.
WITHHELD_PAGE_TEXT = (
    "यो पृष्ठ रोकिएको छ: व्यक्तिगत विवरण",
    "Page withheld: contains personal data",
)


def _line_band(page: fitz.Page, rects: list[fitz.Rect]) -> fitz.Rect:
    """The full-width band (as the page is DISPLAYED) through the line ``rects`` sit on.

    ``rects`` are in unrotated page space, like every locator box. A line runs across the
    displayed page, so the band is built there -- full displayed width, the line's height
    padded by a third -- and turned back: on a /Rotate 90 page it is a vertical strip in
    unrotated space.
    """

    line = fitz.Rect(rects[0])
    for rect in rects[1:]:
        line |= rect
    shown = line * page.rotation_matrix
    pad = shown.height / 3
    band = fitz.Rect(0, shown.y0 - pad, page.rect.width, shown.y1 + pad)
    return (band * page.derotation_matrix).normalize() & _unrotated_rect(page)


def _placeholder_png(width: float, height: float) -> bytes:
    """A gray render of a page reading :data:`WITHHELD_PAGE_TEXT` (an image: no text layer)."""

    with fitz.open() as scratch:
        page = scratch.new_page(width=width, height=height)
        box = fitz.Rect(36, height / 3, width - 36, height - 36)
        html = "".join(
            f'<p style="text-align:center;font-size:18px">{line}</p>'
            for line in WITHHELD_PAGE_TEXT
        )
        page.insert_htmlbox(box, html)
        page.draw_rect(fitz.Rect(18, 18, width - 18, height - 18), color=(0, 0, 0))
        return page.get_pixmap(dpi=FLATTEN_DPI, colorspace=fitz.csGRAY).tobytes("png")


def _withhold_page(page: fitz.Page) -> None:
    """Replace the whole page -- content, annotations, form fields, links -- by the
    placeholder."""

    for annot in list(page.annots()):
        page.delete_annot(annot)
    for widget in list(page.widgets() or ()):
        page.delete_widget(widget)
    for link in page.get_links():
        page.delete_link(link)
    whole = _unrotated_rect(page)
    _replace_with_image(page, _placeholder_png(whole.width, whole.height))


def _apply_unplaced_fallback(
    doc: fitz.Document,
    source: Path,
    level: str,
    guidance: _Guidance,
    blank_pages: set[int],
    vector_pages: set[int],
    raster_pages: set[int],
    changed_pages: set[int],
    report: PdfRedactionReport,
    legacy_pages: frozenset[int] = frozenset(),
) -> None:
    """``redact_pdf(unplaced_fallback=...)``: what to do with a guided value no exact
    match placed, instead of holding the whole document.

    1. **Line.** Re-locate it fuzzily (:func:`pdf_ocr.relocate_value`) in OCR reads of
       a raster page's ORIGINAL render (a vector page: its glyph map, then -- for what
       is still short -- an OCR read of its render) and black out the
       WHOLE line it sits on, full width. A vector page with such a line becomes a burned
       render of itself (text layer gone), like a flattened page. Each distinct line
       places one occurrence; every line found is blacked out.
    2. **Page** (``level == "page"`` only). A value still short is withheld with its page:
       the page is replaced by a placeholder (:data:`WITHHELD_PAGE_TEXT`). A value whose
       page is unknown (an unanchored transcript) withholds every page that
       :func:`pdf_ocr.partially_shows` it; if NO page does, it stays unplaced and the
       document stays held -- a known value is never published on a page nobody could
       find. Nor is a document published whose every non-blank page would be withheld.

    0. **Transcript surplus** (either level). An unanchored transcript may have MORE
       copies of a value than the document prints (a party's phone repeated in the
       order's summary). A value still short after the line step is not held for that
       when (a) at least one copy of it was placed exactly -- the document does print it,
       and every such print is burned; for a list value (:func:`pdf_ocr.composite_parts`),
       a copy of each member -- and (b) no read of any page (OCR of the raster
       pages' originals and of every vector page's render, the glyph maps) shows any
       other part of it (:func:`pdf_ocr.partially_shows`, outside the prints already
       counted). It is journalled in ``report.transcript_surplus``. Never when the
       document has a legacy-font page: OCR cannot read that page's digits, so "no read
       shows it" would not be evidence.

    Never for a value of a BLANK page (a wrong transcript): that still holds. Whatever
    this does, the residue pass and :func:`_verify` still gate the written file.
    """

    pending = [entry for entry in guidance.missing if entry[3]]
    if not pending:
        return
    keep = [entry for entry in guidance.missing if not entry[3]]
    pages = [n for n in range(doc.page_count) if n not in blank_pages]
    values = guidance.all_values(doc.page_count)
    keys = frozenset(pdf_ocr.match_key(v) for _k, v in values)
    reads: dict[int, list[pdf_ocr.Locator]] = {}
    with fitz.open(source) as original:

        def locators(n: int) -> list[pdf_ocr.Locator]:
            if n not in reads:
                found = list(guidance.reads.get(n, ()))
                if n in raster_pages:
                    # Two OCR reads; a decoded legacy glyph map kept beside them is not one.
                    if sum(1 for loc in found if loc.ocr) < 2:
                        found.append(_second_read(original[n])())
                else:
                    # A vector page: its glyph map, which placed its exact matches.
                    text, rects = page_glyph_map(original[n])
                    found = [pdf_ocr.Locator(text, rects, ocr=False)]
                reads[n] = found
            return reads[n]

        pixels: dict[int, pdf_ocr.Locator] = {}

        def pixel_reads(n: int) -> list[pdf_ocr.Locator]:
            """An OCR read of a VECTOR page's render, only when its glyph map did not
            do: a broken ToUnicode map shows digits its text layer garbles (measured on
            the live dry run: converted court orders), but reading every text page of a
            long order costs minutes, so it is the second resort."""
            if n in raster_pages:
                return []
            if n not in pixels:
                pixels[n] = pdf_ocr.ocr_char_locator(original[n])
            return [pixels[n]]

        # (page, key) -> occurrences still short, and a sample (kind, value).
        short: Counter[tuple[int | None, str]] = Counter()
        sample: dict[tuple[int | None, str], tuple[str, str]] = {}
        forms: dict[tuple[int | None, str], dict[tuple[str, str], None]] = {}
        for page_number, kind, value, _ok in pending:
            group = (page_number, pdf_ocr.match_key(value))
            short[group] += 1
            sample.setdefault(group, (kind, value))
            # Every distinct form: two lists with the same digits (one match key) can
            # split them into different members, and each form's members are checked.
            forms.setdefault(group, {})[(kind, value)] = None
        # ``pending`` carries one sample per match key; take the other forms from the
        # transcript itself.
        for page_number, key in forms:
            for kind, value in (
                guidance.values
                if page_number is None
                else guidance.values_for(page_number)
            ):
                if pdf_ocr.match_key(value) == key:
                    forms[(page_number, key)][(kind, value)] = None
        # The occurrences each group was short before any line fallback credited one:
        # with the exact placements, the transcript's own count (for the journal).
        wanted = Counter(short)

        def print_box(loc: pdf_ocr.Locator, s: int, e: int) -> fitz.Rect | None:
            rects = [r for r in loc.rects[s:e] if r is not None]
            if not rects:
                return None
            box = fitz.Rect(rects[0])
            for r in rects[1:]:
                box |= r
            return box

        def band_of(n: int, loc: pdf_ocr.Locator, s: int, e: int) -> fitz.Rect | None:
            a, b = pdf_ocr.line_span(loc, s, e)
            rects = [r for r in loc.rects[a:b] if r is not None]
            return _line_band(doc[n], rects) if rects else None

        bands: dict[int, list[fitz.Rect]] = {}
        # Per page, the prints (unpadded boxes) that already count for SOME value: every
        # exact print of any guided value (placement credited it), then each print the
        # fallback credits. One print never credits two occurrences -- not `…02`, one
        # edit from both `…01` and `…03`, nor an exact `…03` read by OCR as `…02`.
        owned: dict[int, list[fitz.Rect]] = {}

        def owned_on(n: int) -> list[fitz.Rect]:
            if n not in owned:
                owned[n] = [
                    box
                    for loc in locators(n)
                    for _kind, other in values
                    for s, e in pdf_ocr.locate_value(loc, other, approximate=False)
                    if (box := print_box(loc, s, e)) is not None
                ]
            return owned[n]

        def unowned(n: int, loc: pdf_ocr.Locator) -> pdf_ocr.Locator:
            """``loc`` with every character of an owned print masked out."""
            taken = owned_on(n)
            text = "".join(
                "\u2588"
                if r is not None and any(r.intersects(box) for box in taken)
                else ch
                for ch, r in zip(loc.text, loc.rects)
            )
            return pdf_ocr.Locator(text, loc.rects, loc.ocr)

        matched: set[tuple[int | None, str]] = set()
        for group in list(short):
            page_number, key = group
            kind, value = sample[group]
            found = 0
            candidates = pages if page_number is None else [page_number]
            mine: dict[int, list[fitz.Rect]] = {}
            # The page reads first; a vector page's pixels only for what is still short.
            for read in (locators, pixel_reads):
                for n in candidates:
                    if read is pixel_reads and found >= short[group]:
                        break
                    for loc in read(n):
                        for s, e in pdf_ocr.relocate_value(
                            loc, value, exclude=keys - {key}
                        ):
                            band, box = band_of(n, loc, s, e), print_box(loc, s, e)
                            # A band clipped away (a glyph outside the page box) paints
                            # nothing, so it neither burns nor credits.
                            if band is None or band.is_empty or box is None:
                                continue
                            matched.add(group)
                            # Every candidate line is blacked out. It CREDITS an
                            # occurrence only as a print nothing counts yet: not the
                            # same print read twice (unpadded boxes overlap), not a
                            # print placed exactly, not one credited to another value.
                            bands.setdefault(n, []).append(band)
                            seen = mine.setdefault(n, [])
                            if found < short[group] and not any(
                                box.intersects(other) for other in seen + owned_on(n)
                            ):
                                found += 1
                                owned[n].append(box)
                            seen.append(box)
            report.fallback_lines += [
                {
                    "page": None if page_number is None else page_number + 1,
                    "kind": kind,
                    "shape": pdf_ocr._shape(value),
                }
            ] * found
            short[group] -= found

        withhold: set[int] = set()
        # (page, kind, value, why it still holds)
        left: list[tuple[int | None, str, str, str]] = []
        withheld_for: list[tuple[int | None, str, str]] = []
        for group, count in short.items():
            if count <= 0:
                continue
            page_number, _key = group
            kind, value = sample[group]
            occurrences = [(page_number, kind, value)] * count
            why = "no creditable line match" if group in matched else "no line matches"
            # A list value (`A र B`) counts as printed when each of its members is:
            # the page's one `A र B` may be credited to standalone `A` and `B` the
            # transcript also has, and every such print is burned all the same.
            # Each distinct form of the group with its members (pr-agent on #150: one
            # representative let a member only another form has slip through).
            shapes = [
                (v, tuple(pdf_ocr.composite_parts(k, v) or ())) for k, v in forms[group]
            ]
            parts = tuple(dict.fromkeys(p for _v, ps in shapes for p in ps))
            needles = tuple(dict.fromkeys((value, *(v for v, _ps in shapes), *parts)))
            printed = guidance.placed[_key] > 0 or all(
                ps and all(guidance.placed[pdf_ocr.match_key(p)] > 0 for p in ps)
                for _v, ps in shapes
            )
            if (
                page_number is None
                and printed
                and not legacy_pages
                and not any(
                    pdf_ocr.partially_shows(unowned(n, loc), shown_value)
                    for n in pages
                    for loc in (*locators(n), *pixel_reads(n))
                    # Each list member too: a page showing part of ONE member does not
                    # share a long enough run with the joined digits of the whole list
                    # (CodeRabbit on likhit#150).
                    for shown_value in needles
                )
            ):
                # Every copy the document prints is placed and burned, and nothing on
                # any page shows another: the transcript repeats it more often than
                # the document does.
                report.transcript_surplus.append(
                    {
                        "kind": kind,
                        "shape": pdf_ocr._shape(value),
                        "placed": guidance.placed[_key],
                        "transcript": guidance.placed[_key] + wanted[group],
                    }
                )
                continue
            if level == "page":
                if page_number is not None:
                    shown = {page_number}
                else:
                    # 🛑 Only on evidence nothing counts yet: an exact print already
                    # placed (or a line already credited) is not where the MISSING copy
                    # is, and withholding its page would publish the copy that is.
                    # Every read of every page, the vector pages' pixels included:
                    # stopping at the first source that names a page would clear the
                    # copies only another source shows (a broken ToUnicode map).
                    # A list value: each member too. A page showing part of ONE member
                    # shares too short a run with the joined digits to be named by the
                    # whole list, and withholding only the pages the whole names would
                    # publish it (CodeRabbit on likhit#150). Settled only when the whole,
                    # or every member, is shown somewhere; else the value stays held.
                    shows = {
                        needle: {
                            n
                            for n in pages
                            if any(
                                pdf_ocr.partially_shows(unowned(n, loc), needle)
                                for loc in (*locators(n), *pixel_reads(n))
                            )
                        }
                        for needle in needles
                    }

                    # A member every print of which is placed and burned is accounted
                    # for as the surplus rule counts it -- but never with a legacy page,
                    # whose prints nobody can see (082-cr-0135: one member partly
                    # shown on a page, the other burned everywhere).
                    def accounted(part: str) -> bool:
                        return bool(shows[part]) or (
                            not legacy_pages
                            and guidance.placed[pdf_ocr.match_key(part)] > 0
                        )

                    settled = all(
                        shows[v] or (ps and all(accounted(p) for p in ps))
                        for v, ps in shapes
                    )
                    shown = set().union(*shows.values()) if settled else set()
                if shown:
                    withhold |= shown
                    withheld_for += occurrences
                    continue
                why = "no page shows part of it"
            left += [(*o, why) for o in occurrences]
        if withhold and not set(pages) - withhold:
            # Every page withheld is no document: hold it instead.
            left += [(*o, "every page would be withheld") for o in withheld_for]
            withhold = set()

    for n, page_bands in sorted(bands.items()):
        if n in withhold:
            continue
        page = doc[n]
        if n in raster_pages:
            _burn(page, page_bands)
        else:
            _replace_with_image(page, _burned_render(page, page_bands))
            vector_pages.discard(n)
            raster_pages.add(n)
        report.rects_applied += len(page_bands)
        if n not in changed_pages:
            changed_pages.add(n)
            report.pages_changed += 1
    for n in sorted(withhold):
        _withhold_page(doc[n])
        vector_pages.discard(n)
        raster_pages.add(n)
        report.withheld_pages.append(n + 1)
        if n not in changed_pages:
            changed_pages.add(n)
            report.pages_changed += 1
    guidance.missing = [(p, k, v, False) for p, k, v, _why in left] + keep
    # `fallback` says why each value still holds the document after the fallback.
    report.unplaced = [
        {
            "page": None if p is None else p + 1,
            "kind": k,
            "shape": pdf_ocr._shape(v),
            "fallback": why,
        }
        for p, k, v, why in [*left, *((p, k, v, "blank page") for p, k, v, _ok in keep)]
    ]


def _guided_residue(
    loc: pdf_ocr.Locator, guided: list[tuple[str, str]]
) -> list[tuple[int, int]]:
    """Exact reads of the transcript's removed values on a re-read: spans of ``loc``.

    A list value (:func:`pdf_ocr.composite_parts`) is looked for whole AND part by part:
    it may have been placed part by part, and a further print of one member alone is as
    readable as the list (pr-agent on likhit#150). Each span once.
    """

    return sorted(
        {
            span
            for kind, value in guided
            for needle in (value, *(pdf_ocr.composite_parts(kind, value) or ()))
            for span in pdf_ocr.locate_value(loc, needle, approximate=False)
        }
    )


def _residue_pass(
    data: bytes,
    raster_pages: set[int],
    mode: RedactionMode,
    report: PdfRedactionReport,
    guided: list[tuple[str, str]] | None = None,
) -> bytes:
    """Re-read every raster page of the WRITTEN bytes; burn whatever the rules still find,
    and every exact read of a value the transcript removes (``guided``, every distinct form).

    🛑 **On the saved file, not the in-memory document.** Re-encoding a changed scan alters
    what OCR reads, and so does every box already drawn (segmentation changes around it).
    Measured on the JAW-167 corpus: a re-read of the written outputs found 21 values the
    first pass had missed (wallet and mobile numbers in transaction tables, IMEIs, e-mail
    IDs), all on pages with no transcript. Up to :data:`RESIDUE_ROUNDS` rounds; anything
    still found after that refuses the document.

    The transcript's values too: with an unanchored transcript a value already placed
    elsewhere is not looked for again, so a further print that the first OCR read garbled
    got no box -- and the re-read of the saved file read it exactly (JAW-167: an AG charge
    sheet whose rasterised page still showed four account numbers; the caller's own
    re-read refused it).
    """

    guided = guided or []
    pending = set(raster_pages)
    for round_number in range(1, RESIDUE_ROUNDS + 1):
        if not pending:
            return data
        with fitz.open(stream=data, filetype="pdf") as doc:
            changed: set[int] = set()
            for number in sorted(pending):
                page = doc[number]
                loc = pdf_ocr.ocr_char_locator(page)
                boxes = _record_targets(
                    loc, page, mode, report, f"page_residue_{round_number}"
                )
                for start, end in _guided_residue(loc, guided):
                    boxes += pdf_ocr.span_rects(loc, start, end)
                if boxes:
                    _burn(page, boxes)
                    report.residue_boxes += len(boxes)
                    report.rects_applied += len(boxes)
                    changed.add(number)
            if not changed:
                return data
            _reencode_images(doc)
            data = doc.tobytes(garbage=4, deflate=True, deflate_images=True)
        pending = changed
    with fitz.open(stream=data, filetype="pdf") as doc:
        for number in sorted(pending):
            loc = pdf_ocr.ocr_char_locator(doc[number])
            residue = len(_targets(loc.text, mode, Counter()))
            residue += len(_guided_residue(loc, guided))
            if residue:
                raise ValueError(
                    f"verification failed: OCR still reads {residue} value(s) on page "
                    f"{number + 1} after {RESIDUE_ROUNDS} residue rounds"
                )
    return data


def _reencode_images(doc: fitz.Document) -> None:
    """Undo the size cost of pixel redaction.

    ``PDF_REDACT_IMAGE_PIXELS`` writes a changed image back as lossless Flate: a 5-page
    CCITT/JPEG charge sheet grew from 1.5 MB to 7.4 MB. 1-bit images go back to CCITT and
    gray/colour to JPEG; images that were already lossy are left alone.

    🛑 **8-bit GRAY is re-encoded here, not by ``rewrite_images``.** PyMuPDF 1.27's
    ``rewrite_images(gray=True)`` writes a 3-component JPEG under the image's 1-component
    colour space; MuPDF then renders it wrong -- a black block (a burned value, or a scan's
    solid areas) came back WHITE (measured). A gray pixmap encoded as a gray JPEG and put
    back with ``replace_image`` renders correctly.
    """

    doc.rewrite_images(
        quality=REENCODE_JPEG_QUALITY,
        lossy=False,
        lossless=True,
        bitonal=True,
        color=True,
        gray=False,
    )
    done: set[int] = set()
    for page in doc:
        for xref, smask, _w, _h, bpc, _cs, _alt, _name, filt, *_ in page.get_images(
            full=True
        ):
            if xref in done or smask or bpc != 8 or filt not in ("FlateDecode", ""):
                continue
            done.add(xref)
            pix = fitz.Pixmap(doc, xref)
            if pix.n != 1 or pix.alpha:
                continue
            # The stream swapped in place (no new image object, nothing re-drawn): a gray
            # JPEG under DeviceGray, the parameters of the Flate stream dropped.
            doc.update_stream(
                xref,
                pix.tobytes("jpeg", jpg_quality=REENCODE_JPEG_QUALITY),
                compress=False,
            )
            doc.xref_set_key(xref, "Filter", "/DCTDecode")
            doc.xref_set_key(xref, "DecodeParms", "null")
            # The pixmap already applied any /Decode inversion; keeping it would invert
            # the scan a second time.
            doc.xref_set_key(xref, "Decode", "null")
            doc.xref_set_key(xref, "ColorSpace", "/DeviceGray")
            doc.xref_set_key(xref, "BitsPerComponent", "8")


def redact_pdf(
    source: Path,
    destination: Path | None,
    *,
    mode: RedactionMode = DEFAULT_MODE,
    dry_run: bool = False,
    ocr: bool = False,
    transcript: Mapping[int, str] | str | None = None,
    trusted_unicode: bool = False,
    unplaced_fallback: str | None = None,
) -> PdfRedactionReport:
    """Redact ``source`` into ``destination``, or measure it with ``dry_run``.

    ``destination`` must not exist and must not be ``source``. Raises :class:`ValueError` for
    anything that makes the result untrustworthy -- a page class this module cannot handle, a
    value it cannot locate, or residue in its own output -- and writes nothing when it does.

    ``ocr=True`` lifts the refusal of scanned and legacy-font pages (rule 2): they are read
    with Tesseract (:mod:`likhit.privacy.pdf_ocr`) and burned instead. ``transcript`` maps
    1-based page numbers to that page's UNREDACTED transcript text; every value likhit's text
    path removes from it must be placed on the page by an exact match, or the document
    refuses (``report.unplaced`` names them in a dry run). This is what keeps the published
    PDF from showing what the published text hides.

    A ``str`` ``transcript`` is a whole-document transcript with no page anchors (what
    :func:`~likhit.privacy.pdf_ocr.split_transcript_pages` returns for one): each value
    must then be placed somewhere in the document, as often as the transcript has it.

    ``trusted_unicode=True`` tells this function the text layer is Unicode by
    construction, so a page with little or no Devanagari (an English page) is redacted as
    a Unicode page -- normal detectors, glyph deletion, and the same post-redaction
    verification -- instead of refusing as a legacy-font page. Scanned, blank and
    image-covered pages are classified exactly as without it.

    🛑 **Only for a PDF whose text layer the caller produced itself from Unicode text** (for
    example rendered by Chromium/Gotenberg from HTML or markdown). Never for a third-party
    PDF: a legacy-font page decodes to Latin-looking bytes the detectors cannot read, so
    trusting it would publish its identifiers as a "redacted" document (module rule 2). The
    report records the flag and the pages it changed (``trusted_unicode_pages``).

    ``unplaced_fallback`` (needs ``ocr=True``; default ``None``, off) is what happens to a
    guided value no exact match placed, instead of holding the document:

    - ``"line"``: it is re-located FUZZILY in OCR reads of a raster page's original render (a
      vector page: its glyph map, then an OCR read of it for what is still short)
      (Devanagari/ASCII digits, any spacing and separators, digit look-alike letters,
      ``len // 4`` edits) and the WHOLE line it sits on is blacked out, full width; a
      vector page with such a line becomes a burned render (no text layer). What is
      still not found holds the document, as without the option.
    - ``"page"``: ``"line"`` first; then a value still short has its page replaced by a
      "page withheld: contains personal data" placeholder. A value whose page is unknown
      (an unanchored transcript) withholds every page that shows part of it
      (:func:`pdf_ocr.partially_shows`); if no page does, the document is still held.

    The report lists what it did (``fallback_lines``, ``withheld_pages``). The residue
    pass and the verification of the written file gate the result exactly as before.

    Independently of the option, a scan page whose text layer survives stripping (text
    outside the page box, or in a form XObject) is replaced by a burned render of itself
    rather than refusing the document (``text_layer_rasterised_pages``).
    """

    if not source.is_file():
        raise ValueError(f"no such PDF: {source}")
    if mode is RedactionMode.NONE:
        raise ValueError(
            "mode=none removes nothing; copy the file instead of asking this module to "
            "produce a 'redacted' artifact that is byte-identical to its input"
        )
    if not dry_run:
        if destination is None:
            raise ValueError("a destination is required unless dry_run is set")
        if destination.resolve() == source.resolve():
            raise ValueError(
                "refusing to redact in place: the unredacted original is the retained "
                "record, and overwriting it destroys the only copy of what was removed"
            )
        if destination.exists():
            raise ValueError(f"refusing to overwrite {destination}")
    if unplaced_fallback is not None and unplaced_fallback not in UNPLACED_FALLBACKS:
        raise ValueError(
            f"unplaced_fallback must be one of {UNPLACED_FALLBACKS} or None, "
            f"not {unplaced_fallback!r}"
        )
    if unplaced_fallback is not None and not ocr:
        raise ValueError(
            "unplaced_fallback needs ocr=True: it re-locates values in OCR reads"
        )
    if ocr and not pdf_ocr.tesseract_available("nep+eng"):
        raise ValueError(
            "ocr=True needs the tesseract binary with the nep and eng language data; "
            "refusing rather than passing scanned pages through unread"
        )
    guidance = _Guidance(
        transcript or {}, mode, keep_reads=unplaced_fallback is not None
    )

    report = PdfRedactionReport(
        trusted_unicode=trusted_unicode, unplaced_fallback=unplaced_fallback
    )
    with fitz.open(source) as doc:
        # 🛑 An encrypted document reaches here happily and only fails on the first page
        # access, as a bare `ValueError: document closed or encrypted` from deep inside
        # PyMuPDF. Named here instead, because the caller's next question is "so what do I
        # do", and because the failure must be unambiguously a refusal rather than something
        # that looks like a corrupt file.
        if doc.needs_pass:
            raise ValueError(
                f"{source} is password-protected; its text cannot be read, so it cannot be "
                "redacted. Decrypt it first -- an unreadable document is not an unredacted "
                "one, and must not be emitted as though it had been processed"
            )
        # 🛑 Zero pages is not a clean document. The same argument `likhit-redact scan` makes
        # about an empty tree: a redaction of nothing cannot be distinguished, downstream,
        # from a redaction that found nothing, and this one would write a "redacted"
        # derivative that had never been examined.
        if doc.page_count == 0:
            raise ValueError(
                f"{source} has no pages; refusing to emit a redacted derivative of a "
                "document that was never examined"
            )
        report.pages = doc.page_count
        # A transcript page with no PDF page would have its guided values silently
        # dropped -- the document would pass without the check this argument exists
        # for. A mismatched transcript is the wrong transcript; refuse it.
        outside = sorted(n for n in guidance.pages if not 1 <= n <= doc.page_count)
        if outside:
            raise ValueError(
                f"the transcript has page(s) {outside[:5]} that this {doc.page_count}-page "
                "PDF does not; refusing rather than ignoring their removed values"
            )
        # Decided on the INPUT and carried to `_verify`, because redaction can change a
        # page's class -- see that function.
        classes: dict[int, PageClass] = {}
        image_pages: set[int] = set()
        for page in doc:
            text = page_glyph_map(page)[0]
            page_class = classify_text_layer(page, text)
            if trusted_unicode and page_class is PageClass.LEGACY:
                page_class = classify_text_layer(page, text, trusted_unicode=True)
                if page_class is PageClass.UNICODE:
                    report.trusted_unicode_pages.append(page.number + 1)
            classes[page.number] = page_class
            report.pages_by_class[page_class.value] += 1
            if ocr and page_class is not PageClass.BLANK and _is_image_page(page):
                image_pages.add(page.number)
            if page_class.needs_work:
                report.blocked_pages.append(
                    {"page": page.number + 1, "page_class": page_class.value}
                )

        # 🛑 Rule 2, and before a single annotation is added: a partial redaction of a
        # document whose other pages cannot be read is not a redacted document.
        if report.blocked_pages and not ocr:
            classes_seen = sorted({row["page_class"] for row in report.blocked_pages})
            if not dry_run:
                raise ValueError(
                    f"{len(report.blocked_pages)} of {report.pages} pages are "
                    f"{', '.join(classes_seen)} and cannot be redacted by this module; "
                    "refusing the document rather than emitting one whose unreadable pages "
                    "were passed through unchanged"
                )
            # ⚠️ A dry run **reports** the blockage instead of raising it, and that is the
            # difference between a refusal and a measurement. Rule 2 protects the written
            # artifact; a dry run writes nothing, so there is nothing to protect -- while
            # "which of these 1,283 pages can this tool actually read" is the question
            # anyone pointing it at a corpus has to answer first, and raising made
            # `blocked_pages` unreachable: every report a caller could hold had it empty.
            #
            # Redaction is not attempted. The page census IS the answer here, and counting
            # whatever the detectors scrape off a garbled legacy page would put numbers in
            # the journal that mean nothing.
            return report
        if ocr:
            # With OCR every page class is handled, so nothing blocks the document.
            report.blocked_pages = []

        # Decoders for the document's legacy fonts, read on its legacy pages beside OCR.
        legacy = (
            legacy_font_decoders(doc)
            if ocr and PageClass.LEGACY in classes.values()
            else {}
        )
        vector_pages: set[int] = set()
        raster_pages: set[int] = set()
        blank_pages: set[int] = set()
        # Pages counted in report.pages_changed, so the fallback counts a page once.
        changed_pages: set[int] = set()
        for page in doc:
            number = page.number
            page_class = classes[number]
            if page_class is PageClass.BLANK and number not in image_pages:
                report.pages_by_path["blank"] += 1
                blank_pages.add(number)
                guidance.blank(page, report)
                continue
            if number in image_pages:
                _redact_image_page(page, page_class, mode, report, guidance)
                raster_pages.add(number)
                report.pages_by_path["image"] += 1
                continue
            if page_class is PageClass.UNICODE:
                text, rects = page_glyph_map(page)
                placement = guidance.locate(
                    page, [pdf_ocr.Locator(text, rects, ocr=False)], second_read=False
                )
                if not placement.unplaced or not ocr or guidance.document:
                    guidance.record(page, placement, report)
                    removed = _redact_page(page, mode, report, extra=placement.boxes)
                    if removed or placement.boxes:
                        report.pages_changed += 1
                        report.values_removed += removed
                        changed_pages.add(number)
                    vector_pages.add(number)
                    report.pages_by_path["vector"] += 1
                    continue
                # The glyph layer lacks a value the transcript has (a broken ToUnicode map,
                # a CID font): the text layer is not the page a reader sees. Flatten it.
            _flatten_page(
                page,
                mode,
                report,
                guidance,
                legacy if page_class is PageClass.LEGACY else None,
            )
            raster_pages.add(number)
            report.pages_by_path["flatten"] += 1
        guidance.settle(doc, source, raster_pages, report)
        if unplaced_fallback is not None and guidance.missing:
            # Every raster page was counted by its own path.
            changed_pages |= raster_pages
            _apply_unplaced_fallback(
                doc,
                source,
                unplaced_fallback,
                guidance,
                blank_pages,
                vector_pages,
                raster_pages,
                changed_pages,
                report,
                frozenset(n for n, c in classes.items() if c is PageClass.LEGACY),
            )

        # Rule 3. After the pages, because adding redaction annotations puts entries in the
        # same chain this walks -- ours are consumed by `apply_redactions` above, so by here
        # every annotation left on a page is the document's own.
        #
        # ⚠️ Before the dry-run return, so a measurement counts these surfaces too. The
        # mutations are in-memory and this document is never written on that path; a census
        # that silently omitted every sticky note would be the wrong number to plan with.
        _sweep_outside_content(doc, mode, report)

        if dry_run:
            return report
        if report.unplaced:
            raise ValueError(
                f"{len(report.unplaced)} value(s) the transcript removes could not be placed "
                "exactly on the page (see report.unplaced in a dry run); refusing rather than "
                "publishing a PDF that may show what the published text hides"
            )

        _scrub_document_metadata(doc)
        _strip_hidden_text(doc)
        if raster_pages:
            _reencode_images(doc)
        # Full save, never incremental -- see this module's rule 1.
        data = doc.tobytes(garbage=4, deflate=True, deflate_images=True)

    if raster_pages:
        data = _residue_pass(
            data, raster_pages, mode, report, guidance.all_values(report.pages)
        )
    _verify(data, mode, frozenset(vector_pages), frozenset(raster_pages))

    assert destination is not None
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(data)
    return report
