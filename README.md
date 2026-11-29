# likhit

`likhit` is Jawafdehi's public MarkItDown plugin for Nepal-specific document support.

It extends [MarkItDown](https://github.com/microsoft/markitdown) with Nepal-specific PDF repair, layout-aware Markdown assembly, optional OCR fallback for image-dominant PDFs, and legacy `.doc` support. For PDFs, `likhit` now evaluates multiple extraction paths and returns the best result instead of relying on a single fixed pipeline.

It also ships two things that work on transcripts *after* extraction: a **quality audit** that scores a document on independent damage axes, and **personal-data detection and redaction**. Both are pure-Python and importable on their own — see [Transcript quality](#transcript-quality) and [Personal data](#personal-data).

Owned and maintained by [Jawafdehi](https://jawafdehi.org/).

## Installation

```bash
pip install likhit
```

Two extras name the post-extraction feature sets:

```bash
pip install "likhit[quality]"   # the transcript quality audit
pip install "likhit[privacy]"   # personal-data detection and redaction
```

> **These extras currently install nothing extra.** Both feature sets are pure-stdlib, so
> there is no dependency for an extra to gate, and an extra cannot withhold modules from a
> wheel — `likhit.quality` and `likhit.privacy` are importable after a plain
> `pip install likhit`, and `likhit-audit` / `likhit-redact` are always on your PATH. The
> extras exist to *name* the separable surfaces, so a downstream requirements file can
> record which part of this package it depends on, and to reserve the name for the first
> real optional dependency.

## Project Links

- Website: https://jawafdehi.org/
- GitHub: https://github.com/Jawafdehi/likhit/
- Benchmark: https://jawafdehi.github.io/likhit/ — real, published Government of
  Nepal documents converted with and without OCR, with the extracted Markdown and
  the assertions behind every result
- Contact: inquiry@jawafdehi.org

## Usage

`likhit` is primarily used as a [MarkItDown](https://github.com/microsoft/markitdown) plugin.

### Python

Once installed, enable plugins when creating a `MarkItDown` instance:

```python
from markitdown import MarkItDown

md = MarkItDown(enable_plugins=True)
result = md.convert("path/to/nepali-document.pdf")
print(result.text_content)
```

### MarkItDown CLI

You can also use `likhit` through the standard MarkItDown CLI:

```bash
markitdown --use-plugins path/to/nepali-document.pdf
```

To write the output to a file:

```bash
markitdown --use-plugins path/to/nepali-document.pdf -o output.md
```

To verify the plugin is registered:

```bash
markitdown --list-plugins
```

You should see `likhit` in the output.

### `likhit-save` CLI

This package also installs a small helper CLI that runs MarkItDown with the `likhit` plugin enabled and writes Markdown files for you:

```bash
likhit-save path/to/nepali-document.pdf --out output.md
```

Convert multiple files into a directory:

```bash
likhit-save samples/pressrelease.pdf samples/kanunpatrika.pdf --out-dir converted/
```

Extract only one page or a page range from a PDF:

```bash
likhit-save path/to/nepali-document.pdf --pages 5 --out page-5.md
likhit-save path/to/nepali-document.pdf --pages 2-4 --out pages-2-4.md
```

## Transcript quality

A whole-document Devanagari ratio is not enough to tell a good transcript from a bad one: a
legacy-Kalimati report recovered by this package scored `0.977` while its first line was
untranslated legacy bytes. `likhit.quality` scores a transcript on independent axes —
legacy-ASCII leakage, mojibake, repha loss, numeric damage, structure, repetition, spacing
and matra damage — and **the worst axis wins**, because averaging lets seven clean axes bury
an eighth that is making a positive claim about damage.

```python
from likhit.quality import audit_text

result = audit_text(markdown)
result["verdict"]            # "clean" | "suspect" | "garbled"
result["failing"]            # the axes that are not clean, worst first
result["checks"]["spacing"]  # that axis's verdict and its evidence
```

`audit_text` is pure — text in, verdicts out, no filesystem and no assumptions about how your
corpus is laid out. For a directory, `audit_tree` walks it and takes an optional `enrich`
callback so you can join your own metadata onto each row.

```bash
likhit-audit path/to/markdown --out report.json --workers 8
```

The command **exits non-zero on a tree it cannot evaluate** — missing, not a directory, or
holding no `*.md`. That guard is the point: `rglob` raises nothing for any of those, so
without it an audit of a mistyped path writes a report of zero records and exits 0, which is
indistinguishable from a clean corpus.

## Personal data

`likhit.privacy` separates finding personal data from removing it, and removes a deliberately
narrower set than it finds.

```python
from likhit.privacy import scan_text, redact_inline_text

high_precision, name_shaped = scan_text(markdown)   # counts and shapes, never a match
redacted, journal, counters = redact_inline_text(markdown)
```

`scan_text` **never returns matched text**, so a report of what a corpus contains can be
published beside the corpus. Redaction is anchored on the *label* and replaces only the
value, so a bare digit run can never match and a financial table cannot be touched.

```bash
likhit-redact scan path/to/markdown --out pii-report.json

# Two independent passes. Run BOTH: the first handles a label and value in one span, the
# second a value in a table cell away from its label. Either order works.
likhit-redact redact path/to/markdown --out-tree staged-1 --journal inline.json
likhit-redact redact staged-1 --out-tree staged-2 --journal tables.json --tables
```

> **`--tables` is not optional in practice.** On this corpus, citizenship numbers held in
> table cells are the case the second pass exists for, and the first pass cannot see them.
> A recipe that omits it leaves them in place.

Exit codes are distinguishable on purpose: `0` all documents processed, `1` ran but some
document failed and was skipped — the journal names each one — and `2` refused to start.
A partial redaction that exited `0` would be indistinguishable from a complete one.

Redaction is **never in place**: it reads a tree and writes a staging copy, and refuses if the
destination exists or is the source. Documents with nothing to redact are copied
byte-for-byte rather than rewritten, and the journal records value *shapes* — lengths, digit
counts, separator presence — never a matched digit.

### Redaction modes

A mode names a **policy tier**, not a pass. One call runs whichever passes the tier needs:

```python
from likhit.privacy import redact_text

result = redact_text(markdown)                  # redacts — this is the default
result.text, result.journal, result.values_removed
```

| mode | removes |
|---|---|
| `none` | nothing — output is byte-identical to the input |
| `identifiers` | citizenship numbers, dates of birth |
| `contact` | the above, plus mobile, landline, email |
| `strict` *(default)* | the above, plus bank account, age, passport, Nepali national ID card, voter ID (Nepali and Indian) and Aadhaar, refugee card, driving licence, foreign citizen registration, other personal identity cards, phone IMEI |

Measured over the 13 CIAA annual-report transcripts, by tier:

| tier | values removed | high-precision signals remaining |
|---|---:|---|
| *(none)* | — | bank 32, citizenship 37, DOB 39, email 32, labelled-phone 21, landline 8, mobile 39, PAN 7 |
| `identifiers` | 50 | bank 32, citizenship 33, DOB 10, email 32, labelled-phone 21, landline 8, mobile 39, PAN 7 |
| `contact` | 131 | bank 32, citizenship 33, DOB 10, labelled-phone 2, PAN 7 |
| `strict` | **195** | citizenship 33, DOB 10, labelled-phone 2, PAN 7 |

> **What is left at `strict` is mostly not personal data.** The residual `citizenship` and
> `date_of_birth` counts are the scanner's wide tier matching prose: 10 of them are
> `नागरिकता ऐन, २०६३` — the **Citizenship Act** and its year, a statute citation — and most
> of the rest are four-digit years in sentences like `नागरिकता लिएकोमा मिति २०७०`. The
> scanner is deliberately wider than the remover, and that gap is meant to be disclosed
> rather than chased.
>
> The two remaining `labelled-phone` hits are both the Commission's **own switchboard** in
> the report masthead, where one label covers two numbers on consecutive lines and only the
> first is reachable — see `likhit.privacy.contact` for why a continuation rule is not the
> fix.
>
> The 7 remaining `PAN` hits are **meant to be there**: no tier removes a PAN. See below.

### The line the tiers draw: a person, not a company

> 🛑 **No tier removes a PAN, and that is a decision rather than a gap.** A PAN is a
> *business registration* number and is public by design — printed on invoices, filed with
> the registrar, searchable. No pattern can tell a company PAN from a sole trader's, so a
> rule that removed either would remove both, and removing a contractor's PAN from a
> procurement finding deletes the one identifier a reader can use to check the claim against
> the public register. PANs are **detected and disclosed** instead: the scanner counts them,
> so a corpus report still says how many are present.

That is the distinction the widest tier is built on. `strict` means *remove the personal
details* — citizenship number, date of birth, phone, email, bank account, age, passport and
the other identity-document numbers (Nepali national ID card, voter ID and Aadhaar,
refugee card, driving licence, foreign citizen registration, other personal identity cards,
phone IMEI) —
not *remove every identifier*. Data about a **person** goes; data about a **company** stays,
because in an accountability corpus the company identifiers are the finding.

### Bilingual by requirement, not by courtesy

Every label alternation matches its **English** form as well as its Nepali one, and passport
numbers and internationally-formatted phone numbers have rules of their own.

This is a correctness property rather than a nicety. These documents are bilingual, and the
English is where the *foreign* parties are written: page 1 of `samples/aarop-patra.pdf` is
Nepali prose carrying, in Latin script, one Indian national's `Passport No. Z4362932`,
`Date of Birth: 27 August 1979` and `Mobile Number: 919971766006`. With Nepali-only labels,
`strict` removed the Nepali-labelled mobile two clauses earlier and left all four of those.

> 🛑 A Nepali-only rule does not fail at random. It fails on exactly the people whose details
> were written in English — which in this corpus means foreign nationals and anyone
> transcribed from an English-language document — so the removal set acquires a shape nobody
> chose. That is why this is listed as a defect rather than as coverage.

English widens what counts as a **label** and nothing else: every value still runs the same
three guards, so a wider label cannot admit a wider value.

> 🛑 **No tier removes names, and that is a decision rather than a gap.** Nothing detects a
> Nepali name reliably — the only signals are `श्री` followed by a non-institution token
> (**2,179** hits across those 13 transcripts) and a filled `नाम:` field (**0**). Removing
> parties *other than the accused* needs role assignment — वादी/प्रतिवादी versus witness
> versus relative — which is a modelling project, not a pattern. And for an accountability
> corpus, stripping the names of prosecuted officials would invert the product.

> 🛑 **Redaction is the default, and unredacted output is what you ask for.**
> `likhit-save report.pdf` writes a redacted transcript; `likhit-save report.pdf --redact none`
> writes the unredacted one and says so at WARNING. The reasoning is that this command's
> output is a *file*, and a file outlives the invocation that made it — nobody reading
> `report.md` six months later can tell whether redaction was considered. The safe default is
> the one where forgetting produces the harmless outcome.
>
> `--redact none` is a legitimate thing to want — the retained original, internal casework and
> the research corpus all need it — so it is one flag and not a fight.

Redaction **fails closed**: if a pass raises, nothing is written. Falling through to the
unredacted text it was asked to clean is the one outcome worse than not converting at all.

### PDF in, redacted PDF out

```bash
likhit-redact pdf aarop-patra.pdf --out redacted.pdf --journal redaction.json --mode contact
```

This is a **true removal** *and* a drawn box: the value is gone from the extracted text and
from the file's bytes, and a black rectangle is left where it stood. Only the value is
removed — the label beside it is kept, because redaction is located from the detector's own
character offsets mapped to per-glyph rectangles rather than by searching the page for the
value's digits.

> The mark is not decoration. PyMuPDF fills a redaction with **white** unless told otherwise,
> which removes the value and leaves a page a reader cannot interpret: an unexplained gap
> reads the same as a scanner dropping a line or a court leaving a field blank. The box says
> that a removal happened and roughly how much; the journal says of what kind; and the
> transcript carries the typed marker (`[REDACTED:PHONE-NO]`) that will not fit inside a
> ten-digit span in a font that has no Devanagari.

> 🛑 **It refuses any PDF it cannot read, and that is the point.** Only a page whose text
> layer is Unicode Devanagari can be redacted today. A page carrying a legacy pre-Unicode font
> decodes to Latin-looking bytes, so the detectors find almost nothing in it — measured on two
> CIAA annual reports, the raw text layer yields **1 and 4** high-precision hits where
> `likhit`'s decoded output yields **16 and 62**, and in both cases the only survivors are the
> ASCII email addresses. "No personal data found" on such a page is not a finding, so those
> pages refuse the document rather than being passed through unchanged. A pure scan refuses
> for the same reason: it needs bounding-box OCR, which `likhit`'s LLM-vision OCR cannot
> provide because it returns text without coordinates. `--ocr` (below) is how those pages
> are redacted instead of refused.

#### PDFs you rendered yourself: `--trusted-unicode`

The Devanagari-ratio test cannot tell an **English** page from a legacy-font one: both are
Latin codepoints. A PDF the caller produced itself from Unicode text (HTML or markdown
rendered by Chromium/Gotenberg) is Unicode by construction, so the caller can say so:

```bash
likhit-redact pdf article.pdf --out redacted.pdf --journal redaction.json \
    --mode strict --trusted-unicode
```

(Python: `redact_pdf(..., trusted_unicode=True)`.) A page with little or no Devanagari is
then redacted as a Unicode page (same detectors, glyph deletion, same verification of the
written file) instead of refusing. Scanned, blank and image-covered pages are classified
exactly as without it. The journal records `trusted_unicode` and the pages it changed
(`trusted_unicode_pages`). 🛑 **Never use it on a third-party PDF**: on a real legacy-font
page it would publish the identifiers the detectors cannot read.

#### Scans and legacy-font pages: `--ocr`

```bash
likhit-redact pdf charge-sheet.pdf --out redacted.pdf --journal redaction.json \
    --mode strict --ocr --transcript charge-sheet.unredacted.md
```

With `--ocr` (Python: `redact_pdf(..., ocr=True, transcript={page: text})`) every page class
is handled. It needs the `tesseract` binary with the `nep` and `eng` language data
(tessdata_best `nep` is what was measured; point `TESSDATA_PREFIX` at it if it is not the
system default) and refuses to start without them.

- **Scan** (an image covers half the page or more, whatever its text layer claims): Tesseract
  reads a 300-dpi render and returns a box per character; the boxes of every value are burned
  into the scan's **pixels**, and the page's **whole** text layer is deleted, since a scanner's
  invisible OCR layer carries digits nobody has checked.
- **Legacy-font page**, or a Unicode page whose glyph layer lacks a value the transcript has
  (a broken ToUnicode map): the page is replaced by a burned 200-dpi render of itself.
  On a legacy-font page (Preeti, Kantipur, PCS Nepali, Himali and kin -- by font name, or
  an ordinary-named font whose text likhit's content detection reads as legacy keystrokes,
  as when Word's Preeti text is printed without the face) the glyphs are also **decoded in
  place** with likhit's own legacy maps, word by word (so a short i lands after its
  consonant: `hGd ldlt` is `जन्म मिति`), each digit and number separator keeping its own
  glyph's box (they decode one to one and are never reordered; other letters of a
  reordered word get the word's box): Preeti's `(*%!@#` is read as `९८५१२३` on those six
  glyphs. The rules and the transcript values are matched on that decoded text beside the
  OCR read, so a value is found in either form (Unicode where typed in Unicode, its legacy
  encoding where typed in Preeti); its exact match places it, and its glyph boxes are
  burned. Only glyphs the page's render shows count: a glyph is kept only if removing the
  text layer changes the render inside its box (so not render mode 3, white on white, covered by a
  later image or box, outside the page box, or drawn over by a different glyph, whose
pixels it would otherwise be credited with). English set in a content-detected legacy face
is kept as English, by conversion's own Latin vetoes. One physical print counts once, however
  many times the text layer draws it (double-struck text). The journal lists these pages
  in `legacy_glyph_pages`.
- **Unicode page**: glyphs deleted as before.

To see which values were not placed, before or instead of writing:

```bash
likhit-redact pdf charge-sheet.pdf --journal unplaced.json --dry-run \
    --mode strict --ocr --transcript charge-sheet.unredacted.md
# exit 1 when any value is unplaced; unplaced.json lists page, kind and a fully
# masked shape for each (never the value)
```

`--transcript` is the document's *unredacted* likhit transcript (split on its
`<!-- likhit:page N -->` anchors). Every value likhit's text redaction removes from a page
— every pass, the table pass included — must be found **exactly** on that page, or the
document is refused and the journal's `unplaced` lists the misses (kind and masked shape).
A transcript **without** anchors is whole-document guidance: each value may be on any page,
and must be found there as often as the transcript has it; what the first read misses is
looked for again with the second read on every rasterised page, and a miss is journalled
with `page: null`.
A value the transcript wrote as a list (two phone numbers `98…/98…` or `98… वा 98…`, two
accounts joined by `र`, two addresses) that the page never prints joined is placed part by
part, and counts as placed only when **every** part is found exactly (each part a whole
phone number, account or address; accounts split only at a list word, a comma or a
semicolon; a value whose pieces would be fragments stays whole; a list of passports splits
at a comma, slash, semicolon or list word, each part a whole passport number; a list word
typed with no spaces between two numbers, `…४५६७र०१-…`, splits too). A value wrapped over
lines -- an address at any character, a long number at a line break, either with or
without a hyphen at the break -- is matched whole. A long number (6+ digits) may also be
split over lines or table cells: a bare line break, a blank run wider than a separator
run, or a cell boundary (the next glyph on the same printed row 0.8 glyph heights or more
away, even when the text layer puts only a line break or nothing between them) -- once
for a 6-7 digit value, up to `n // 4` times from 8 digits; Devanagari, ASCII or mixed
digits. Such a match must still stand alone: a digit glued on before or after it is a
longer number, unless it sits in another cell of the row or the neighbouring lines are,
line for line, another number wrapped the same way (a column of numbers in a narrow cell:
the same fragment lengths, nothing but digits and separators on those lines). A digit the text layer glues on with nothing between
but the page prints a cell away does not make a number longer. A transcript value that
spans a blank line (a table row number and the account after it) is split into its
blocks; a value or block under 3 digits with no address is dropped (it could never be
placed, and identifies nobody: a row number, a lone list word).

A Unicode page is read again after its removal pass (up to 3 passes): a second number on
the next line (`ना.प्र.नं. ११११११,` ⏎ `२२२२२२`) is matched by the rules only once the first
is gone, and is removed then rather than found by verification on the output.
That is what keeps a published PDF from showing what the published transcript hides; an
approximate OCR match still gets a box, but never counts as proof. After the save, every
raster page of the **written** file is OCR'd again and anything the rules still find --
or any exact read of a value the transcript removes (a further print the first read
garbled, of a value already placed elsewhere) -- is burned (up to two rounds, then
refusal). Changed scans are re-encoded (CCITT for 1-bit,
JPEG q75 otherwise), because pixel redaction writes them back as lossless Flate.

A scan page whose text layer survives that deletion (a glyph straddling the page edge is
kept by a whole-page redaction) is replaced by a burned 200-dpi render of itself instead of
refusing the document; the journal lists it in `text_layer_rasterised_pages`. A flattened
page gets a fresh content stream holding only its render, for the same reason.

**Unplaced values: `--unplaced-fallback line|page`** (Python:
`redact_pdf(..., ocr=True, unplaced_fallback="line"|"page")`; default off, so a value no
exact match places holds the document as above). With it:

- `line`: the value is looked for again, **fuzzily**, in OCR reads of each raster page's original
  render; a vector page in its glyph map first and, only for what is still short, in an OCR
  read of its render (a broken ToUnicode map garbles digits the picture shows): Devanagari or ASCII digits, any spacing and
  separators between them, `o`/`O`/`l`/`I` read for 0/1, and up to `len // 4` digit edits
  (short values still need their label or ID column; an address within `len // 6` edits).
  A window whose digits are exactly ANOTHER removed value is that value's print and is
  skipped. The **whole line** it sits on is blacked out, full page width; a vector page with
  such a line becomes a burned render (no text layer). Each distinct line places one
  occurrence. The whole line is burned, but each distinct PRINT credits at most one
  occurrence: never a print already placed exactly (of any value), nor one already
  credited to another value -- that would count one print twice while the missing copy
  stays visible. A garbled copy on the same line as an exact print is its own print and
  can be credited. Digits joined across a word (`12345 बीच 678901`) are two fields, not a
  match, and an address needs a whole token within the edit budget (never its local part
  alone). What is still short holds the document.
- `page`: `line` first; a value still short has its **page replaced by a placeholder**
  ("यो पृष्ठ रोकिएको छ: व्यक्तिगत विवरण / Page withheld: contains personal data", an image,
  no text layer; the page's annotations, form fields and links go too). For a value whose
  page is unknown (a transcript without anchors) the rule is: withhold **every page that
  shows part of it** -- a long number sharing half its digits (at least 4) in a row with one
  written number on the page, a short one equal to a written number, an address sharing its
  local part within one edit, all on what no placed or credited print already accounts
  for -- and if **no** page does, the document stays held: a known
  value is never published on a page nobody could find. A document whose every non-blank
  page would be withheld is held too, and a value of a blank page (a transcript that is not
  this PDF's) always holds.
- Either level, **transcript surplus**: a transcript without anchors may have MORE copies
  of a value than the document prints (a phone repeated in the order's summary). A value
  still short after the line step is not held for that when at least one copy was placed
  exactly (and burned, with every other exact print) -- for a list value (`A र B`), a copy
  of each member, which the transcript may also list on its own -- and no read of any page -- the
  raster pages' OCR reads, every vector page's glyph map and an OCR read of its render --
  shows any other part of it (the `page` rule's test above). It is journalled in
  `transcript_surplus` (kind, masked shape, copies placed and copies in the transcript).
  Never in a document with a legacy-font page: OCR cannot read a Preeti page's digits, so
  "no read shows it" would not be evidence there.

The journal lists `fallback_lines` and `withheld_pages` (kind and masked shape, never the
value), and each `unplaced` row that still holds says why in `fallback` (`no line matches`,
`no creditable line match`, `no page shows part of it`, `every page would be withheld`, `blank page`). Every page the fallback changes is a raster page afterwards, so the post-save OCR
residue loop and the verification of the written file gate the result exactly as before.

Measured on 23 archive PDFs (439 pages: AG charge sheets, CIAA press releases, OAG reports;
JAW-167): 80 of 84 hand-verified sensitive numbers on the JAW-51 gold pages covered, the 4
misses all shared with the text path; 0 values found by a fresh OCR re-read of the outputs;
52.8 MB in, 50.9 MB out; about 0.05 s per text page and 19 CPU-seconds per scanned page.

Document metadata, XMP and embedded attachments are scrubbed too — a document redacted only
where someone looked is worse than one nobody redacted. Saves are always full saves with
`garbage=4`, never incremental: an incremental save appends a revision and leaves the original
content recoverable inside the same file.

The same rule reaches the three surfaces that hold text but sit outside every page's content
stream, where `apply_redactions` cannot see them: **annotations**, **form-field values** and
**bookmark titles**. A sticky note reading "call him on 98…" otherwise survives a redaction
that removed the same number from the page beneath it. An annotation carrying a value is
deleted whole rather than rewritten — rewriting its text leaves its pre-rendered appearance
stream holding the old string — while a field value and a bookmark title are redacted in
place, since neither has an appearance this would be guessing about. The written file is then
re-read and refuses if anything in the removal set survived on any of them.

### Scope

`identifiers` is the formally adjudicated scope — citizenship numbers and dates of birth —
and it is narrow on purpose: anchoring on the *label* means a bare digit run can never match,
so a financial table cannot be touched.

Everything above it is a widening: the default removes the personal details rather than only
the two adjudicated classes, because `identifiers` alone removes 0.3% of the personal data
detected in the charge-sheet corpus. The one cost it knowingly accepts:

- **A bank account cited as the evidence of a transfer *is* the claim.** Removing it protects
  nobody and deletes the finding. `strict` removes it anyway; use `--redact contact` where
  the account numbers are the evidence.

PANs were the other candidate for that list and are **not removed at all** — see
[the line the tiers draw](#the-line-the-tiers-draw-a-person-not-a-company).

> **Passport numbers sit at `strict`, not at `identifiers`** — and that is not a judgement
> that they are less personal. A passport number is plainly an identity-document number of
> the same class as a citizenship number. But `identifiers` *is* the formally adjudicated
> scope, and that adjudication names two classes; a caller choosing it is choosing "the scope
> I was authorised for", so quietly adding a third would break the only promise that tier
> makes.

Age is anchored on `उमेर`/`Age` and never on `वर्ष` or `years` alone. A `वर्ष`-adjacent rule matches **413**
spans across the CIAA corpus and most of them are *durations* — `# वर्षको लागि रु #,#` is a
contract term, `प्रमाणपत्र जारी भएको # वर्षभित्र` a deadline, `सेवा प्रवेश गरेको ## वर्षमा`
years of service. Removing those would delete the financial evidence the corpus exists for.
The `उमेर` anchor matches **20**, of which 2 are a statutory retirement age rather than a
person's.

### What likhit does

`likhit` adds behavior beyond MarkItDown in these places:

- **PDF**: `likhit` intercepts PDF inputs, runs the default MarkItDown PDF converter first, and then decides whether to keep that result, retry with Nepal-specific extraction, or add an OCR candidate for image-dominant pages. It prefers direct `likhit` extraction immediately when known Nepali repair fonts are detected.
- **DOC**: Legacy Microsoft Word `.doc` files are handled by `likhit`'s own extraction pipeline.
- **DOCX**: `.docx` files are still handled by MarkItDown's built-in Word converter, even when plugins are enabled.

### Supported document types
- PDFs, including Nepal-specific born-digital PDFs and image-dominant PDFs that may need OCR
- Legacy `.doc` files
- `.docx` passthrough via MarkItDown


### OCR Configuration

For image-dominant or scanned PDFs, `likhit` can add an OCR extraction candidate through `markitdown-ocr` when OCR is configured.

Required model configuration:

```bash
export MARKITDOWN_OCR_MODEL="your-model-name"
```

You can also provide the model through `OPENAI_MODEL` or `GEMINI_MODEL`.

Authentication options:

1. OpenAI-compatible provider with a standard OpenAI key:

```bash
export OPENAI_API_KEY="your-api-key"
```

2. OpenAI-compatible provider with a custom base URL:

```bash
export OPENAI_API_KEY="your-api-key"
export OPENAI_BASE_URL="https://your-provider.example/v1/"
export MARKITDOWN_OCR_MODEL="your-model-name"
```

3. Gemini using the OpenAI compatibility endpoint:

```bash
export GEMINI_API_KEY="your-gemini-api-key"
export GEMINI_MODEL="gemini-2.5-flash"
```

When `GEMINI_API_KEY` is set, `likhit` automatically uses Gemini's OpenAI-compatible base URL unless you explicitly override `OPENAI_BASE_URL`.

Optional variables:

```bash
export MARKITDOWN_OCR_PROMPT="Custom OCR instructions"
```

#### Recipe: a vision model on your own machine

Ollama, llama.cpp and vLLM all serve an OpenAI-compatible endpoint, so no `likhit`
change is needed — and no page image leaves the machine:

```bash
ollama pull qwen2.5vl:7b

# Ollama ignores the key; the client refuses to start without one
export OPENAI_API_KEY="ollama"
export OPENAI_BASE_URL="http://127.0.0.1:11434/v1"
export MARKITDOWN_OCR_MODEL="qwen2.5vl:7b"

likhit-save scanned-notice.pdf --out notice.md
```

#### Recipe: AWS Bedrock, through a gateway

Bedrock does not speak the OpenAI API, so put a translating proxy in front of it.
The proxy resolves AWS credentials the usual way — `AWS_PROFILE`, environment
variables or an instance role — and `likhit` only ever sees an OpenAI endpoint:

```bash
pip install 'litellm[proxy]'
litellm --model bedrock/anthropic.claude-sonnet-5

# whatever you configured the proxy to accept
export OPENAI_API_KEY="local-proxy-key"
export OPENAI_BASE_URL="http://127.0.0.1:4000/v1"
export MARKITDOWN_OCR_MODEL="bedrock/anthropic.claude-sonnet-5"
```

Any vision-capable model your account has enabled will do; swap the model id for
one you have access to.

#### Recipe: Surya 2.5 for scanned Nepali, on your own machine

[Surya 2.5](https://github.com/datalab-to/surya) is an open-weight OCR model. On 9
scanned Attorney General charge-sheet pages from the JAW-51 gold set it read 97.7% of
digit fields (86 of 88) and 96.9% of person names, against about 82% / 84% for
Tesseract `nep` on the full 112-page set. It needs its
own request (a fixed prompt, image first) and answers in HTML, so it is a separate
engine rather than a `MARKITDOWN_OCR_MODEL`:

```bash
# llama.cpp, with the GGUF and mmproj from Datalab's Surya 2.5 release
llama-server -m surya-2.5-Q8_0.gguf --mmproj surya-2.5-mmproj.gguf \
  --jinja --special --ctx-size 16384 --host 127.0.0.1 --port 8080

export LIKHIT_OCR_ENGINE=surya
export LIKHIT_SURYA_BASE_URL="http://127.0.0.1:8080/v1"
# optional, recommended: rules + a free Tesseract cross-check that flags digit disputes
export LIKHIT_OCR_POSTPROCESS=1
export LIKHIT_OCR_SECOND_READER=tesseract
likhit-save scanned-charge-sheet.pdf --out charge-sheet.md
```

Optional: `LIKHIT_SURYA_MODEL` (default `datalab-to/surya-ocr-2.5`; llama-server
accepts any name), `LIKHIT_SURYA_API_KEY` (only if your server checks one),
`LIKHIT_SURYA_MAX_TOKENS` (default 12288; a page that hits it is treated as failed,
not kept half-read) and `LIKHIT_SURYA_TIMEOUT` (seconds, default 1800). An explicit
`llm_client` passed to `convert()` still wins over `LIKHIT_OCR_ENGINE`.

`likhit` resizes each page the way Surya's own client does and turns the answer into
text: headings, paragraphs and Markdown tables; signature and picture blocks are
dropped. Speed: on a CPU it is minutes per page (1–12 min on a shared 8-core host),
so for more than a handful of pages run the server on a GPU. The weights are free for
organisations under $5M in revenue or funding (modified OpenRAIL-M); check the
licence for anything larger.

#### Checking the OCR: rules and a Tesseract cross-check

Three switches, all off by default, apply to any OCR engine after the refusal gate:

```bash
export LIKHIT_OCR_POSTPROCESS=1          # BS dates, case/section numbers, amounts, loops
export LIKHIT_OCR_SECOND_READER=tesseract  # a free second reading (needs `tesseract` + `nep`)
export LIKHIT_OCR_TESSERACT_LANG=nep     # the default
export LIKHIT_OCR_REREAD=1               # ask the vision model about disputed spans
```

Digit spans the two readings disagree on are settled only when one side is a
well-formed value (a valid BS date, correct lakh grouping, a case-number shape) and
the other is not. Anything else keeps the first reading and is counted in a
`<!-- likhit:ocr-review spans=N -->` marker on the page, for a person to check.
Surya cannot answer a free-form question, so with `LIKHIT_OCR_ENGINE=surya` the
re-read is skipped and disputed spans stay in that marker. On the same 9 pages, Surya
plus the rules and a Tesseract check flagged 21 spans (about 2 a page), and both of
Surya's digit misses were among them; nothing was changed by a guess.

#### When OCR actually runs

`likhit` adds an OCR candidate only for pages whose text layer cannot serve them
(see [Architecture](#architecture) below), so configuring a vision backend does
not mean paying for one on every document. In the published benchmark, 13 of 16
Government of Nepal documents are converted without a single vision call; only the
image-only scans need one.

If OCR is left unconfigured, `likhit` still converts. It logs that a page needed
OCR and returns the best result it could reach without it, rather than failing:

```text
PDF converter: OCR appears necessary, but OCR is not configured.
Set OPENAI_API_KEY or GEMINI_API_KEY, plus MARKITDOWN_OCR_MODEL, to enable markitdown-ocr.
```

## Architecture

The high-level PDF pipeline is:

1. MarkItDown loads the plugin when `enable_plugins=True` or `--use-plugins` is used.
2. For PDF inputs, `likhit` reads the file and optionally slices it to the requested page range.
3. `likhit` scans embedded fonts. If it detects known Nepali repair fonts such as Kalimati broken-CMap fonts or legacy remap fonts, it tries the Nepal-specific extraction pipeline immediately.
4. `likhit` also runs the default MarkItDown PDF converter and keeps that result as a candidate.
5. `likhit` analyzes the PDF pages. If the file looks image-dominant with a suspicious text layer and OCR is configured, it adds an OCR candidate.
6. If the default Markdown output looks suspicious for Nepali text, `likhit` retries extraction with its own PDF pipeline.
7. The Nepal-specific PDF pipeline can apply:
   - Kalimati broken-CMap repair
   - Devanagari reordering
   - Devanagari spacing normalization
   - Legacy-font remapping through `npttf2utf`
8. After extraction, `likhit` checks whether the document matches a whole-document semantic structure such as a single-column notice.
9. PDF layout ordering is assigned locally while assembling content blocks, so single-column, row-aligned, and two-column regions can coexist in one file.
10. If multiple candidate outputs exist, `likhit` scores them and returns the best one.




## Project Layout

- `src/likhit/_plugin.py`: MarkItDown plugin entry point and converter registration
- `src/likhit/converters/`: plugin converters for PDF and legacy DOC inputs
- `src/likhit/nepali_pdf_repair.py`: reusable Nepal-specific PDF repair layer
- `src/likhit/markdown_assembly.py`: generic Markdown assembly for the default conversion path
- `src/likhit/extractors/`: extraction strategies (PDF, DOC)
  - `font_based.py`: PDF extraction with Nepali font repair
  - `docx_based.py`: legacy DOC text extraction
- `src/likhit/handlers/`: structure-aware handlers and detection logic
- `src/likhit/renderers/`: Markdown rendering
- `src/likhit/devanagari.py`: Devanagari character classes and matra-damage patterns shared across the package
- `src/likhit/quality/`: transcript quality axes, tree walker and `likhit-audit`
- `src/likhit/privacy/`: personal-data signals, redaction passes, placeholder vocabulary and `likhit-redact`
- `tests/`: conversion, extraction, and plugin coverage
  - `tests/integration/`: end-to-end integration tests 
  - `tests/integration/test_data/`: committed test fixtures (PDF, DOCX, DOC samples)

## Development

`likhit` uses [uv](https://docs.astral.sh/uv/) for dependency management, and the
rest of Astral's toolchain — [ruff](https://docs.astral.sh/ruff/) for linting and
formatting, [ty](https://github.com/astral-sh/ty) for type checking.

Install the project together with its dev dependencies:
```bash
uv sync
```

Install the pre-commit hooks once per clone:
```bash
uv run pre-commit install
```

### Testing

Run all tests:
```bash
uv run pytest           # ~63s
uv run pytest -n auto   # ~21s on 64 cores, ~31s on 4 — same results
```

`-n auto` (pytest-xdist) is not in `addopts`, because worker startup is a net
loss on the single-file runs that dominate local iteration — use plain `pytest`
for those. CI passes `-n auto` itself. `pyproject.toml`'s
`[tool.pytest.ini_options]` comment carries the measured worker-count table.

Run only the end-to-end integration suite:
```bash
uv run pytest tests/integration
```

**Read [`docs/writing-tests.md`](docs/writing-tests.md) before adding one.** `likhit`
reads adversarial input, and several classes of defect here are invisible to a suite
that merely passes — that file covers how to prove a test bites, and the
library-specific traps a test can be blind to.

The default suite is hermetic and should report executed tests only. Checks that need
private PDFs, unvendored fonts, paid OCR, or an adversarial external fixture are explicit
manual commands; their prerequisites and CI coverage are in
[`docs/writing-tests.md`](docs/writing-tests.md#external-checks-are-manual-not-skipped).

### Gates

CI runs the following. Run them yourself before opening a pull request:

```bash
uv run ruff check .           # lint — gated
uv run ruff format --check .  # formatting — gated
uv run pytest -n auto         # tests — gated (CI uses -n auto; plain works too)
uv run ty check               # types — ADVISORY, see pyproject.toml
```

`ty` is advisory rather than a gate: it is pre-1.0, and several of this package's
dependencies (PyMuPDF among them) ship no type information, so the rule families
it cannot yet see through are silenced in `pyproject.toml`. Read its output; do
not ignore it. **`ty check` reports a different number depending on the scope you give
it and on whether the worktree has a `.venv`** — see
[`docs/writing-tests.md`](docs/writing-tests.md#ty-has-three-different-correct-answers-and-they-differ-by-their-denominator).

Before concluding a fix did or did not land in `main`, read
[Checking whether a fix is actually in `main`](docs/writing-tests.md#checking-whether-a-fix-is-actually-in-main)
— `git cherry` and `git patch-id` are both insufficient here, in two independent ways.


## References

- MarkItDown: https://github.com/microsoft/markitdown
- MarkItDown sample plugin: https://github.com/microsoft/markitdown/tree/main/packages/markitdown-sample-plugin

## License

Licensed under the [Hippocratic License 3.0](./LICENSE), an [Ethical Source](https://ethicalsource.dev) license. See [LICENSING.md](./LICENSING.md) for details.

## Ownership

`likhit` is owned and maintained by Jawafdehi.

- Organization: Jawafdehi
- Website: https://jawafdehi.org/
- GitHub: https://github.com/Jawafdehi/likhit/
- Contact: inquiry@jawafdehi.org
