"""Detect personal-data *signals* in a transcript, without ever emitting a match.

Two tiers, because the two questions have different costs and different strengths:

``high_precision``
    An occurrence is evidence on its own -- contact details and labelled identifiers.
    Cheap enough to run exhaustively, so no sampling caveat applies to it.
``name_shaped``
    Counts that need a denominator rather than standing alone.

🛑 **The honorific trap this exists to avoid.** ``श्री`` is applied to offices as readily as
to people in Nepali government prose, so a bare count of it is not a PII signal at all. It
is counted as personal only when the following token is **not** an institution word, and
:data:`INSTITUTION` is that exclusion list.

🛑🛑 **This module never returns matched text, and that is a design constraint rather than an
oversight.** A report on what personal data a corpus contains must be publishable alongside
the corpus; one that quotes its matches is itself a disclosure. Callers get counts and
shapes. ``test_scan_returns_no_matched_text`` holds the line.

Detecting is not removing: :mod:`likhit.privacy.redact` and
:mod:`likhit.privacy.redact_tables` remove a deliberately *narrower* set than this finds,
and the difference is meant to be disclosed rather than quietly closed.
"""

from __future__ import annotations

import re
from collections import Counter

from ..devanagari import ANY_DIGITS
from .placeholders import PLACEHOLDER_PATTERN
from .redact import (
    AADHAAR_LABEL_VALUE,
    BANK_LIST_VALUE,
    BANK_NAME_VALUE,
    BANK_TRAILING_LABEL_VALUE,
    BIRTH_REGISTRATION_LABEL_VALUE,
    CITIZENSHIP_MISREAD_LABEL_VALUE,
    CITIZENSHIP_SHAPE_VALUE,
    DRIVING_LICENCE_SHORT_LABEL_VALUE,
    CITIZENSHIP_ABBREVIATED_LABEL_VALUE,
    CITIZENSHIP_ISSUED_IN_NAME_VALUE,
    DRIVING_LICENCE_LABEL_VALUE,
    FOREIGN_REGISTRATION_LABEL_VALUE,
    IDENTITY_CARD_LABEL_VALUE,
    IMEI_LABEL_VALUE,
    NATIONAL_ID_LABEL_VALUE,
    PASSPORT_LABEL_VALUE,
    REFUGEE_ID_LABEL_VALUE,
    VOTER_ID_DIGITS_LABEL_VALUE,
    VOTER_ID_LABEL_VALUE,
    _OTHER_FIELD_CUE,
    count_rule_values,
)


# --- high-precision: an occurrence is evidence on its own -------------------
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
# Nepali mobile: 10 digits opening 97/98, either script, optional separators.
MOBILE = re.compile(
    rf"(?<![{ANY_DIGITS}])[९9][७८78][\s-]?[{ANY_DIGITS}]{{8}}(?![{ANY_DIGITS}])"
)

#: 🛑 **A mobile number glued to a contact name plus one stray digit.** WhatsApp and Viber
#: contact names copied into a verdict (JAW-74) come out as ``NAME2`` followed directly by
#: the number -- ``HARI KC2##########`` -- so the ten digits sit behind an eleventh, and
#: :data:`MOBILE`'s digit lookbehind refuses them. The lookbehind here requires a Latin letter
#: (or ``_``) then exactly one digit, so the number is found and the name's digit is kept.
#:
#: ⚠️ It is not "any 97/98 run behind one digit": that is what an account or amount looks
#: like. The letter before the stray digit is what says this is a name with a number on it.
MOBILE_AFTER_NAME_DIGIT = re.compile(
    rf"(?<=[A-Za-z_][{ANY_DIGITS}])[९9][७८78][{ANY_DIGITS}]{{8}}(?![{ANY_DIGITS}])"
)

#: 🛑 **A mobile number typed with one digit too many**, identified by the word after it.
#: ``###########  न.को मोवाईल प्रयोग गर्ने`` ("who uses mobile no. …") in a JAW-74 verdict is
#: an eleven-digit 98-number, so :data:`MOBILE`'s ten-digit shape stops short and refuses it.
#: Eleven digits alone are an account as often as a phone, so the rule needs the following
#: *phone* word -- every spelling of मोबाइल the corpus uses, फोन or सिम -- to accept one.
MOBILE_EXTRA_DIGIT = re.compile(
    rf"(?<![{ANY_DIGITS}])[९9][७८78][{ANY_DIGITS}]{{9}}(?![{ANY_DIGITS}])"
    r"(?=[^\S\n]*(?:नं?\.?|नम्बर)?[^\S\n]*(?:को)?[^\S\n]*"
    r"(?:मोबाइल|मोबाईल|मोवाईल|मोवाइल|फोन|सिम))"
)
# Kathmandu-style landline 01-4XXXXXX and the generic 0N-NNNNNNN shape.
LANDLINE = re.compile(
    rf"(?<![{ANY_DIGITS}])[०0][{ANY_DIGITS}]-[{ANY_DIGITS}]{{6,7}}(?![{ANY_DIGITS}])"
)

#: Labels after which a number is a **document identifier, not a telephone**.
#:
#: 🛑 Nothing about the digits can separate the two. :data:`LANDLINE` is a pure shape match,
#: `0N-NNNNNN`, and a Nepali driving licence number (`सवारी चालक अनुमतिपत्र`, abbreviated
#: `स.चा.अ.पत्र`) is exactly that shape. Only the label distinguishes them.
#:
#: Measured on the 25th annual report, page 191, which enumerates eleven licences seized in a
#: licence-tampering case: **six matched :data:`LANDLINE` and five did not.** The five
#: survivors were not spared by any rule -- they are `००६-`-prefixed, where the digit
#: lookbehind rejects the match, or five-digit, below the `{6,7}` bound. So the pattern was
#: destroying an arbitrary majority of a single enumeration whose licence numbers **are the
#: evidence** in that finding, and leaving the remainder in place beside the holes.
#:
#: 🛑 **Applied by both :func:`scan_text` and :mod:`likhit.privacy.contact`.** This package's
#: contract is that the disclosure and the removal agree about what is present -- see that
#: module's header on why it imports these patterns rather than restating them. Counting a
#: licence number as a landline in the published "what remains" report is the same defect as
#: removing it, so suppressing it in only one place would trade a redaction bug for a
#: reporting bug.
#: Horizontal space, optionally crossing **one** line break. The break is not hypothetical:
#: in the measured sentence one entry reads `…रामशरण श्रीमलको स.चा.अ.पत्र\nनं.०६-४८०२०२`,
#: with the label ending a line and its `नं.` opening the next. Refusing to cross it left
#: that one licence removed while the other five were spared -- the arbitrary split this rule
#: exists to end. Kept explicit rather than widened to `\s*` so the limit stays readable.
_DOCUMENT_ID_GAP = r"(?:[^\S\n]*\n)?[^\S\n]*"

DOCUMENT_ID_LABEL = re.compile(
    rf"स\.चा\.अ\.पत्र(?:को)?{_DOCUMENT_ID_GAP}(?:नं|नम्बर)?\.?{_DOCUMENT_ID_GAP}$"
)


def introduced_by_document_id_label(text: str, start: int) -> bool:
    """Is the value at ``start`` introduced by a :data:`DOCUMENT_ID_LABEL`?

    🛑 **The ``$`` anchor is what confines this, not the 32-character slice.** The pattern
    must match *ending* at the value, and the gap it allows is a handful of characters, so a
    licence mentioned earlier in a sentence cannot reach a real phone number later in it --
    which matters, because these documents put both in one paragraph. The slice is a bounded
    read, nothing more; widening it to 200 changes no result. Recorded because the obvious
    reading is the other way round, and a later edit that drops the anchor while keeping the
    window would look like a narrowing and behave like a removal.
    """

    return DOCUMENT_ID_LABEL.search(text[max(0, start - 32) : start]) is not None


# 🛑 **A phone number that :data:`MOBILE` cannot see, found by its label instead.** `MOBILE`
# anchors on the 97/98 opening of a *Nepali* number, so a foreign one in an international
# format is invisible to it -- and these documents carry them. Page 1 of
# ``samples/aarop-patra.pdf`` reads `Mobile Number: 919971766006`, an Indian number written
# with its country code, which every pattern above leaves in place.
#
# 🛑🛑 **Label-anchored, never a bare digit run.** The reason is the one
# :mod:`likhit.privacy.redact` gives for all of its rules: a free-floating 7-15 digit pattern
# would match figures out of a financial table, and this project's redaction history is 572
# real hits against **11,215 non-secret values clobbered**. The label is what makes the
# adjacent digits a phone number.
#
# ⚠️ The value window admits at most ONE separator between digits. A looser
# `[\s\-]*` lets the window run out of the number and swallow the next figure on the line.
#
# ⚠️ **A label glued to the end of a longer word is not a label**, and the two scripts need
# different guards to say so. Without one, `Himobile 1234567` was a labelled phone number.
#
# 🛑 ``\b`` works for the Latin forms and is **silently useless** for the Devanagari ones.
# Python's ``\w`` follows ``str.isalnum()``, and a Devanagari vowel sign is category ``Mn``
# -- not alphanumeric -- so ``\b`` *succeeds* between `को` and `सम्पर्क` and `कोसम्पर्क` kept
# matching. The script-range lookbehind is what actually holds there.
#
# 🛑 **The abbreviated and misspelt labels are where the leaks were** (JAW-167 pilot: 11 of
# 884 sampled charge-sheet transcripts). `(मो.नं. ##########)` and `(मो.न. #########)` sit
# after a party's name, OCR has misread the number into a shape that does not open 97/98,
# so `MOBILE` cannot see it, and `मो.नं.` was not a label here, so nothing removed it.
# The abbreviations need their dot (`मो.`, `फो.`, `टे.`): bare `मो`/`फो` start ordinary
# words. `सं.` is deliberately absent -- it is संवत् (a year) as often as सम्पर्क.
# `नं`/`न.` is matched with the conjunct `र्` the PDF glyph layer puts in front of it
# (`र्नं.`), and the anusvara-less `न` needs its dot or a non-letter after it, so it never
# takes the first letter of the next word.
_PHONE_LABEL_LATIN = (
    r"mobile|mob\b\.?|cell(?:ular)?|phone|ph\b\.?|tel(?:ephone)?|contact|fax"
)
_PHONE_LABEL_DEVA = (
    r"सम्पर्क|मोबा(?:इ|ई|य)ल|मोवा(?:इ|ई)ल|टेलि(?:फ|फ़)ोन|टेली(?:फ|फ़)ोन|(?:फ|फ़)ोन|दूरभाष"
    r"|(?:मो|फो|फ़ो|टे)\."
)
_PHONE_LABEL_SUFFIX = (
    r"(?:[^\S\n]*(?:no\.?|number|#|नम्बर|नंबर"
    r"|(?:र्)?न(?:ं)?\.?(?![\u0900-\u0963\u0970-\u097f])))?"
)
PHONE_LABEL = (
    rf"(?:\b(?:{_PHONE_LABEL_LATIN})"
    rf"|(?<![ऀ-ॿ])(?:{_PHONE_LABEL_DEVA}))"
    rf"{_PHONE_LABEL_SUFFIX}"
)

# 🛑 **Whitespace is admitted ONLY between a country code and the number, and this is the
# whole safety argument for the rule.** A value window that let `[\s-]` separate any two
# digits ran straight out of the number and into whatever figure came next: `फोन नं.:
# ९८४१२३४५६७ २०७५` matched `९८४१२३४५६७ २०७५` as one 14-digit "phone number" and deleted the
# year, and `Phone: 1234567 2075 2076` took both. That is the 11,215-non-secret-values
# failure reproduced exactly, by a rule added to prevent a disclosure.
#
# A Nepali mobile hid it during testing: `MOBILE` matches those first and the overlap guard
# then drops the over-captured span, so the bug was only reachable on a number `MOBILE`
# cannot see -- which is precisely the set this rule exists for.
#
# Hyphens stay free (`01-4123456`, `9851-234567`); only the space is constrained. A number
# written `+91 99717 66006`, with a space mid-number, is therefore missed. That is the
# deliberate direction: this rule's job is the number `MOBILE` cannot see, and a miss is
# recoverable where a deleted audit figure is not.
#: 🛑 **At most one line break between the label and its value.** A bare ``\s*`` binds a label
#: to a number any distance away so long as only whitespace lies between, and in text
#: extracted from a PDF that reaches across blank lines into the next block:
#: `फोन नं.:\n\n\n२०७५०१२३` redacted a *date* as a phone number. One break is required
#: rather than zero, because the real case needs it -- the CIAA masthead prints
#: `फोन नं.:` and its number on the following line.
_LABEL_VALUE_GAP = r"[^\S\n]*[:ः]?[^\S\n]*[-–]?[^\S\n]*\n?[^\S\n]*"

# 🛑 **Any shape after a phone label, 6-15 digits -- but each widening has a reason and a
# stop** (JAW-167). OCR misreads a mobile into a shape `MOBILE` refuses (`८४१…`, 8-11
# digits), so after a label the shape itself is not checked. What the value may be:
#
# * one run of 6-15 digits, hyphens free between any two (`०१-४१२३४५६`, a misread
#   `८४१२३४५६७`); the floor was 7 and is 6 because a dropped OCR digit makes a 7-digit
#   landline 6;
# * digit groups separated by single spaces ONLY when the groups cannot be a run plus the
#   next figure: a first group opening 0/9 (area code, mobile prefix) followed by one group
#   of 2-8 digits or two short ones (`०६१ ५२३४५६`, `९८४ १२३ ४५६७`), or the 3-3-4 / 4-3-3
#   grouping a mobile is written in. A full run is taken by the first branch and stops
#   there, so `९८४१२३४५६७ २०७५` keeps its year and `Phone: 2075 2076` is still no phone;
# * a list -- more full numbers after `/` or `,` (`९८४…/९८५…`); :mod:`.contact` removes
#   each item on its own.
#
# What it may not be, even after a phone label: a date (`२०८१/०१/०२`, `2081-01-02`), a
# fiscal year (`०८१-०८२`), or a figure followed by a money or count word (`रु`, `लाख`,
# `जना`). The value is an atomic group, so a refused tail is not retried shorter.
_PD = f"[{ANY_DIGITS}]"
#: The value ends here: no further digit, no hyphen-digit (`…345-6` is a longer value, not
#: a phone plus a stray `-6`), and no decimal part or percent sign (a figure, not a phone).
_PHONE_END = rf"(?!{_PD}|-{_PD}|\.{_PD}|[^\S\n]*%)"
_PHONE_RUN = rf"{_PD}(?:-?{_PD}){{5,14}}{_PHONE_END}"
#: The digit floor is spelled out per grouping, not checked by a lookahead: a lookahead
#: counted digits past the end of what the branch consumed, so `Phone: 0 12 3 456` let the
#: two-group branch take `0 12` (3 digits). First group `a` digits, then `b` (and `c`):
#: every alternative below has a + b (+ c) >= 6.
_S1 = r"[^\S\n]"
#: The grouping is an atomic group and the end check comes after it: once a grouping has
#: matched, a refused tail (`०१२ ३४५ ६७८९.५०`, a `%`) rejects the value instead of letting
#: a shorter grouping (`०१२ ३४५`) through.
_PHONE_GROUPED = (
    rf"(?>[०0९9](?:"
    # three groups: a >= 2, or a == 1 with b + c >= 5
    rf"{_PD}{{1,4}}{_S1}{_PD}{{2,4}}{_S1}{_PD}{{2,5}}"
    rf"|{_S1}(?:{_PD}{{3,4}}{_S1}{_PD}{{2,5}}|{_PD}{{2}}{_S1}{_PD}{{3,5}})"
    # two groups: b >= 6 - a
    rf"|{_S1}{_PD}{{5,8}}|{_PD}{_S1}{_PD}{{4,8}}|{_PD}{{2}}{_S1}{_PD}{{3,8}}"
    rf"|{_PD}{{3,4}}{_S1}{_PD}{{2,8}})"
    rf"|{_PD}{{3}}{_S1}{_PD}{{3}}{_S1}{_PD}{{4}}"
    rf"|{_PD}{{4}}{_S1}{_PD}{{3}}{_S1}{_PD}{{3}}){_PHONE_END}"
)
_PHONE_NOT_DATE = (
    rf"(?!{_PD}{{2,4}}[-/.]{_PD}{{1,2}}[-/.]{_PD}{{1,2}}(?!{_PD}))"
    rf"(?!{_PD}{{3,4}}[-/]{_PD}{{2,3}}(?![{ANY_DIGITS}-]))"
)
#: A money or count WORD, whole: `रु`/`रू` with a dot or standing alone, never the start of
#: a longer word (`रुकुम`, `रुपेश` are a place and a name, and the number before them is
#: still a phone).
_PHONE_NOT_AMOUNT = (
    r"(?![^\S\n]*(?:(?:रु|रू)\.|(?:रु|रू|रुपैयाँ|रुपैयां|रुपैया|लाख|करोड|हजार|जना|वटा|प्रतिशत)"
    r"(?![\u0900-\u0963\u0970-\u097f])|(?:N?Rs)\b))"
)
#: One number of the value, checked on its own: not a date, and not followed by an amount
#: word. Applied to every list member, so `८४१…, ५००००० रुपैयाँ` keeps the phone and stops
#: the list before the amount instead of rejecting both.
#: The shape is an atomic group: once it has matched, a refused amount tail rejects the
#: number rather than letting a shorter grouping (`०१२ ३४५` of `०१२ ३४५ ६७८९ रुपैयाँ`) through.
#: A country code may open a grouped number too (`+977 ८८४ १२३ ४५६७`), but only with its
#: `+`: a bare short figure before a grouping is as likely another figure as a prefix.
#: The date guard runs again AFTER a country code, on the local digits: before it,
#: `+977 2081-01-02` passed the guard at `+` and the date was taken as the number.
_PHONE_ONE = (
    rf"{_PHONE_NOT_DATE}(?>\+?(?:{_PD}{{1,3}}[^\S\n])?{_PHONE_NOT_DATE}(?:{_PHONE_RUN})"
    rf"|(?:\+{_PD}{{1,3}}[^\S\n])?{_PHONE_NOT_DATE}{_PHONE_GROUPED})"
    rf"{_PHONE_NOT_AMOUNT}"
)

PHONE_LABELLED = re.compile(
    rf"(?:{PHONE_LABEL}){_LABEL_VALUE_GAP}"
    rf"(?P<val>(?>{_PHONE_ONE}(?:[^\S\n]*[/,][^\S\n]*{_PHONE_ONE})*))",
    re.I,
)

#: How :mod:`.contact` splits a ``phone_labelled`` list into its numbers.
PHONE_LIST_SEPARATOR = re.compile(r"[^\S\n]*[/,][^\S\n]*")
# Labelled identifiers: the label is what makes the adjacent digits personal.
#
# ⚠️ **Each label alternation carries its English form as well as its Nepali one.** These
# documents are bilingual -- a charge sheet naming a foreign national writes that person's
# details in English in the middle of otherwise Nepali prose -- and a scanner that reads only
# the Nepali label reports "no personal data" over a page that is carrying it in Latin script.
# That is the same failure the module docstring describes for a legacy-font page: a zero that
# is a blind spot rather than a finding.
LABELLED = {
    # 🛑 **Left as measured. Three attempts to narrow it were each wrong, in a
    # different direction, and the reason is that this pattern serves two masters
    # that disagree:**
    #
    # * the platform's gate wants **detector ⊆ remover** — anything reported that
    #   no rule can remove refuses the document forever, because the sweep runs at
    #   `on_residue="raise"`;
    # * the published disclosure wants **detector ⊇ reality** — a real identifier
    #   that goes uncounted understates what the corpus holds.
    #
    # A 5-digit citizenship number sits in the gap: real, and below
    # `redact.DIGIT_BOUNDS`'s measured floor of 7. What each attempt traded:
    #
    # 1. a flat floor of five stopped counting `११-२२-३३-४४४४`, a removable
    #    10-digit identifier whose longest contiguous run is four;
    # 2. a year-shape exclusion on bare four-digit runs admitted runs the floor
    #    refuses, reopening refuse-forever from the other end;
    # 3. a separator-adjacency rule used `[-/.]`, which is neither the remover's
    #    set (`- / whitespace` plus the danda) nor a superset of it — measured,
    #    space- and danda-separated values stopped being counted while
    #    dot-separated ones became countable-but-unremovable.
    #
    # ⚠️ The resolution is not in this file. It is for the GATE to distinguish
    # residue a rule can remove from data detected and deliberately out of scope
    # — `materials.redaction.residual_classes` in JawafdehiAPI — and it wants its
    # own measurement of how many documents each reading refuses. Narrowing this
    # pattern cannot do it.
    # 🛑 **A number marker is required between the label and the digits.** Without one this
    # read any number within 40 characters of the word "citizenship" as a certificate
    # number, and over the CIAA annual reports that was overwhelmingly wrong: of 35
    # detections surviving redaction, 11 were `नागरिकता ऐन, २०६३` -- the Citizenship *Act*'s
    # year -- around 14 were decision or letter dates, and 6 were real numbers.
    #
    # ⚠️ **This narrows the DISCLOSURE, which is normally the wrong lever**, and the
    # exception is specific. `redact.DOB_YEAR_LABEL_VALUE` records the rule: do not teach
    # the scanner to stop counting a value that is still in the text, because the residue
    # number then falls while the data stays. That reasoning assumes the thing counted IS
    # personal data. A statute's year is not personal data under any reading, so declining
    # to count it removes a miscount rather than hiding a value -- and the gate in
    # `materials.redaction.residual_classes` consumes this number to decide whether text is
    # publishable at all, so a miscount here strands whole documents.
    "citizenship": re.compile(
        rf"(?:(?:नागरिकता(?:को|मा|का|की)?\s*(?:प्रमाणपत्र|प्रशासन|प्र\.?)?\s*(?:नम्बर|नं\.?|न\.)"
        rf"|citizenship(?:\s*certificate)?\s*(?:no\.?|number))"
        # One line break straight after the marker: extractors wrap `नं` / value onto two
        # lines, and the remover's gap crosses that break, so a count that refused it
        # under-reported residue the remover would have taken (JAW-167, ag/60206).
        #
        # 🛑 **Another field's cue ends the reach, on either line** -- the remover's own veto
        # (`redact._OTHER_FIELD_CUE`). `नागरिकता नं मिति २०८०/०१/०१` is an issue date, which
        # the remover rightly keeps; counting it handed the gate a residue no rule clears
        # and withheld the document (CodeRabbit on #140).
        rf"(?:[^\S\n]*\n)?(?:(?!{_OTHER_FIELD_CUE.pattern})[^\n]){{0,40}}?[{ANY_DIGITS}]{{4,}})",
        # 🛑 **The abbreviated label (`ना.प्र.नं.` and its spellings) is not here: it is
        # counted through its remover, `RULE_COUNTED` below.** A copied 40-character reach
        # counted the date in `ना.प्र.प्र.नं. मिति २०८०/०१/०१`, which the remover's gap
        # rightly refuses, so the gate withheld a document for a value no rule removes
        # (CodeRabbit on #137).
        re.I,
    ),
    # 🛑 **`pan` is detected here and removed nowhere**, which is the decision rather than a
    # gap: a PAN is a *business registration* number, public by design, and removing a
    # contractor's PAN from a procurement finding deletes the identifier a reader needs to
    # check the claim against the public register. See `redact.INLINE_RULES`.
    #
    # 🛑 **Case-sensitive, and the acronym is the reason.** Adding `re.I` for the English
    # suffix also makes `\bPAN\b` match the ordinary English word -- `frying pan 123456789`
    # was a match. The corpus has 7 uppercase `PAN` and 0 lowercase, so the flag buys nothing
    # and costs a whole false-positive class.
    #
    # 🛑🛑 **No Devanagari abbreviation alternation, deliberately.** A draft matched
    # `प\.?ा\.?न\.?`, which has 0 occurrences in the corpus in its dotted form and whose
    # undotted reading is `पान` -- betel leaf, an ordinary word appearing 4 times. It matched
    # `पान १२३४५६७८९` as a PAN. An invented label form does not merely fail to help; here it
    # would inflate a published count, and in a remover it would be a new way to delete data.
    "pan": re.compile(
        rf"(?:स्थायी\s*लेखा\s*(?:नम्बर|नं)|\bPAN\b)[^\n]{{0,30}}?[{ANY_DIGITS}]{{6,}}"
    ),
    "bank_account": re.compile(
        rf"(?:खाता\s*(?:नम्बर|नं|न\.)|account\s*(?:no|number))[^\n]{{0,30}}?[{ANY_DIGITS}]{{6,}}",
        re.I,
    ),
    # 🛑 **The label reads what `redact._DOB_LABEL` reads, not more.** JawafdehiAPI's
    # residue gate withholds a whole transcript for one date of birth this finds after a
    # strict pass, so a label wider than the remover's strands documents over values that
    # are not dates of birth at all. Two had drifted:
    #
    # * bare `जन्मदर्ता` -- birth *registration*. Every municipal audit report tabulates
    #   its civil-registration services ("births registered | 1234"), and 61 of the
    #   Auditor General's 2081/82 local-level reports lost their transcript to it.
    #   `जन्म दर्ता मिति` (a date) and a birth-registration *number* (`जन्मदर्ता नं.`,
    #   which no rule removes, so it stays residue) are still counted.
    # * `d.o.b` with every dot optional and no right edge matched the start of any
    #   `dob...` word (`Dobali Construction | 123456.78`). A letter after the `b` now
    #   ends it; `DOB:`, `D.O.B.` and `dob 14/04/1983` still count.
    "date_of_birth": re.compile(
        rf"(?:जन्म\s*(?:मिति|दर्ता(?:को)?\s*(?:मिति|(?:प्रमाणपत्र\s*)?(?:नम्बर|नं|न\.)))"
        rf"|date\s*of\s*birth|\bd\.?o\.?b(?![a-z]))"
        rf"[^\n]{{0,30}}?[{ANY_DIGITS}]{{4,}}",
        re.I,
    ),
    "phone_labelled": PHONE_LABELLED,
}

#: Kinds counted through their removal rules rather than a separate detector pattern.
#:
#: 🛑 These rules (JAW-73, JAW-74) are label- or frame-anchored as tightly as the remover
#: itself, so a looser detector would only add values no rule removes -- found-and-left
#: residue that refuses a document forever at the publishing gate. Counting through the
#: remover keeps the two in step: a value is reported exactly when a ``strict`` pass would
#: still take it. ``citizenship`` and ``bank_account`` keep their :data:`LABELLED` patterns
#: and ADD these counts; the four identity-card kinds are counted here alone.
#:
#: 🛑 ``passport`` moved here from :data:`LABELLED` (JAW-79). Its detector was a copy of the
#: remover's Latin-prefixed shape, so when the remover missed an all-digit number the
#: detector missed it too, and the residue check passed four live passport numbers. A copy
#: drifts; counting through the remover cannot. It also counts every number in a list --
#: ``findall`` over a label counted one per label.
RULE_COUNTED: dict[str, tuple[re.Pattern[str], ...]] = {
    "citizenship": (
        CITIZENSHIP_ISSUED_IN_NAME_VALUE,
        CITIZENSHIP_ABBREVIATED_LABEL_VALUE,
        CITIZENSHIP_MISREAD_LABEL_VALUE,
        CITIZENSHIP_SHAPE_VALUE,
    ),
    "bank_account": (BANK_NAME_VALUE, BANK_TRAILING_LABEL_VALUE, BANK_LIST_VALUE),
    "passport": (PASSPORT_LABEL_VALUE,),
    "national_id": (NATIONAL_ID_LABEL_VALUE,),
    "voter_id": (VOTER_ID_LABEL_VALUE, VOTER_ID_DIGITS_LABEL_VALUE),
    "aadhaar": (AADHAAR_LABEL_VALUE,),
    "refugee_id": (REFUGEE_ID_LABEL_VALUE,),
    "imei": (IMEI_LABEL_VALUE,),
    "driving_licence": (
        DRIVING_LICENCE_LABEL_VALUE,
        DRIVING_LICENCE_SHORT_LABEL_VALUE,
    ),
    "foreign_registration": (FOREIGN_REGISTRATION_LABEL_VALUE,),
    "identity_card": (IDENTITY_CARD_LABEL_VALUE, BIRTH_REGISTRATION_LABEL_VALUE),
}

# --- name-shaped: needs a denominator --------------------------------------
# Institution words that follow `श्री` in ordinary government prose.
INSTITUTION = (
    "कार्यालय गाउँपालिका नगरपालिका उपमहानगरपालिका महानगरपालिका मन्त्रालय "
    "विभाग समिति आयोग परिषद् संस्था कम्पनी बैंक विद्यालय अस्पताल प्रतिष्ठान "
    "निर्देशनालय सचिवालय अदालत प्राधिकरण निगम कोष केन्द्र शाखा इकाई डिभिजन "
    "नेपाल सरकार संघ प्रदेश जिल्ला"
).split()
SHRI = re.compile(r"श्री\s*([^\s,।\n]{2,})")
SIGNATURE = re.compile(r"हस्ताक्षर|दस्तखत|सही\s*[:ः]")
# A name field with something after the separator.
NAME_FIELD = re.compile(r"(?:^|\n)\s*नाम\s*[:ः]\s*(\S+)")


def scan_text(t: str) -> tuple[Counter, Counter]:
    """Return ``(high_precision, name_shaped)`` counters. Never any matched text.

    🛑 **Registered placeholders are stripped first, because this scanner can otherwise
    detect its own redactions.** The markers this package writes spell out the kind they
    replaced -- ``[REDACTED:CITIZENSHIP-NO]``, ``[REDACTED:PAN-NO]`` -- and several label
    alternations here match on exactly those words. With a case-insensitive `citizenship`
    alternative, `[REDACTED:CITIZENSHIP-NO]) ... २०१५` is a citizenship hit: the label is the
    redaction marker and the "value" is a year four tokens away. Measured over the 13 CIAA
    transcripts, that was **+3 phantom citizenship signals** on redacted text.

    That is not a cosmetic over-count. This scanner's output is the *disclosure* -- the
    report published beside the corpus saying what personal data remains -- so a redaction
    that makes the "remaining" number go **up** turns the one artifact a reader checks the
    redaction against into an argument that it failed.

    ⚠️ ``\\bPAN\\b`` had the same collision latent against ``[REDACTED:PAN-NO]`` and happened
    not to fire only because no 6-digit run followed one closely enough. Stripping handles
    the class rather than the instance.

    🛑 **Blanked to its own width, not collapsed.** Every labelled pattern here is
    *distance*-bounded -- ``[^\\n]{0,40}?`` between a label and its digits -- so replacing a
    25-character marker with one space pulls everything after it 24 characters closer and can
    invent a hit that the unredacted text did not have: ``फोन [REDACTED:EMAIL] 1234567``
    scored a labelled phone that way. Same-width blanking removes the word without moving
    anything, which keeps every window measuring the distance it was calibrated against.

    🛑🛑 **Blanked to NEWLINES, so a window cannot bridge a redaction.** Same-width spaces
    fixed the distance but not the crossing: every labelled pattern is bounded by
    ``[^\\n]``, so a label whose value was removed could still reach *past* the placeholder
    to the next number on the line and report that instead. Measured, this was the dominant
    residue on the CIAA annual reports --
    ``नागरिकता नं.[REDACTED:CITIZENSHIP-NO] मिति २०४४।१०।१७`` scored a citizenship number
    whose "value" was the certificate's **issue date**, 25 blanked characters away.

    That is the worst shape this scanner has, because the count is consumed by
    ``materials.redaction.residual_classes`` to decide whether a document may be published
    at all: the value the label introduced *was* removed, and the document was held back
    anyway. Newlines preserve the width -- so nothing moves, and the paragraph above still
    holds -- while terminating every ``[^\\n]``-bounded window at the redaction, which is
    exactly where it should end. It also retires the ``फोन [REDACTED:EMAIL] 1234567``
    phantom named above rather than merely bounding it.

    ⚠️ A value that is genuinely still present is unaffected: it is found through its own
    label, on its own side of the placeholder. Pinned by
    ``test_a_second_unremoved_value_is_still_detected``.

    ⚠️ This lowers published residue counts without text changing, which is normally the one
    thing this function must not do -- see ``redact.DOB_YEAR_LABEL_VALUE``. The exception is
    that the number being dropped was never the label's value; the label's real value is in
    the placeholder. Declining to count it removes a miscount, not a disclosure.
    """

    t = PLACEHOLDER_PATTERN.sub(lambda m: "\n" * len(m.group(0)), t)
    hp = Counter()
    hp["email"] = len(EMAIL.findall(t))
    # The two near-miss mobile shapes are disjoint from MOBILE and from each other: each
    # refuses a digit on the side the others need one, so adding the counts never counts one
    # number twice.
    hp["mobile"] = (
        len(MOBILE.findall(t))
        + len(MOBILE_AFTER_NAME_DIGIT.findall(t))
        + len(MOBILE_EXTRA_DIGIT.findall(t))
    )
    # Not `findall`: a licence number has the landline shape, so the count has to consult
    # the label in front of each match. See :data:`DOCUMENT_ID_LABEL`.
    hp["landline"] = sum(
        1
        for m in LANDLINE.finditer(t)
        if not introduced_by_document_id_label(t, m.start())
    )
    for k, rx in LABELLED.items():
        hp[k] = len(rx.findall(t))
    # Shapes whose detector IS their remover -- see `redact.count_rule_values`.
    # The misread-label and bare-shape citizenship rules also reach a number LABELLED has
    # just counted, so those spans are blanked first and one number is counted once.
    for k, patterns in RULE_COUNTED.items():
        rest = t
        if k == "citizenship":
            rest = LABELLED[k].sub(lambda m: "\n" * len(m.group(0)), t)
        hp[k] += count_rule_values(rest, patterns)

    ns = Counter()
    shri_total = shri_personal = 0
    for m in SHRI.finditer(t):
        shri_total += 1
        tok = m.group(1)
        # `tok.startswith(w)` implied `w in tok`, so the first clause was dead. Dropped
        # rather than kept for symmetry, because it disguised what the rule actually is:
        # substring-anywhere, not prefix. With three-character entries (`कोष`, `संघ`, `आयोग`)
        # that is broader than "institution words that FOLLOW the honorific" reads, so this
        # can under-count a real person whose name happens to contain one. Left as measured
        # rather than narrowed: the exclusion list was calibrated against this behaviour, and
        # tightening it is a change to the signal, not a cleanup.
        if not any(w in tok for w in INSTITUTION):
            shri_personal += 1
    ns["shri_total"] = shri_total
    ns["shri_not_institution"] = shri_personal
    ns["signature_marker"] = len(SIGNATURE.findall(t))
    ns["name_field_filled"] = len(NAME_FIELD.findall(t))
    return hp, ns
