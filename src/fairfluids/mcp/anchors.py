"""Verify that an extracted claim is actually in the source.

Every non-tabular fact an LLM submits must come with a verbatim quote from the
parsed document. This module checks that the quote is really there. An
unverifiable quote means the fact was invented, paraphrased, or taken from
somewhere other than this paper — all three are rejected at the tool boundary,
before anything reaches a document.

Matching is deliberately tolerant of *typography* and intolerant of *content*.
A PDF parser mangles whitespace, hyphenates across line breaks, and turns
ligatures and dashes into whatever it feels like, so an exact byte match would
reject honest quotes. It must not, however, tolerate a changed number or a
different compound name — so normalisation only touches characters that carry no
meaning, and the similarity threshold is high.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Optional

#: Below this ratio a quote is not considered present. High on purpose: at 0.90
#: a short quote can differ by a digit, which is exactly the failure this guards.
DEFAULT_THRESHOLD = 0.95

#: Quotes shorter than this are too weak to anchor anything — "water" occurs in
#: every paper and proves nothing.
MIN_QUOTE_CHARS = 12

_DASHES = dict.fromkeys(map(ord, "‐‑‒–—―−"), "-")
_QUOTES = {
    ord("‘"): "'", ord("’"): "'", ord("‚"): "'",
    ord("“"): '"', ord("”"): '"', ord("„"): '"',
}
_LIGATURES = {"ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi", "ﬄ": "ffl"}


def normalize(text: str) -> str:
    """Collapse typographic noise, keeping every character that carries meaning.

    Case, whitespace runs, dash and quote flavours, ligatures and soft hyphens
    go; letters, digits and punctuation stay.
    """
    text = unicodedata.normalize("NFKC", text)
    for lig, plain in _LIGATURES.items():
        text = text.replace(lig, plain)
    text = text.translate(_DASHES).translate(_QUOTES)
    text = text.replace("­", "")  # soft hyphen
    # A hyphen at a line break is the parser's, not the author's.
    text = re.sub(r"-\s*\n\s*", "", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip().lower()


@dataclass(frozen=True)
class AnchorResult:
    """Whether a quote was found, and how well."""

    verified: bool
    score: float
    reason: str
    #: Character offset of the best match in the normalised source, if any.
    offset: Optional[int] = None
    #: What the source actually says there — the evidence for a human reviewer.
    matched_text: Optional[str] = None

    def as_dict(self) -> dict:
        return {
            "verified": self.verified,
            "score": round(self.score, 4),
            "reason": self.reason,
            "offset": self.offset,
            "matched_text": self.matched_text,
        }


def verify_quote(
    quote: str,
    source: str,
    *,
    threshold: float = DEFAULT_THRESHOLD,
    min_chars: int = MIN_QUOTE_CHARS,
) -> AnchorResult:
    """Check that *quote* occurs in *source*.

    Exact (post-normalisation) containment wins immediately. Otherwise the best
    matching window of the source is scored, so a quote that survived the
    parser slightly mangled still verifies while a fabricated one does not.
    """
    if not quote or not quote.strip():
        return AnchorResult(False, 0.0, "the quote is empty")

    needle = normalize(quote)
    if len(needle) < min_chars:
        return AnchorResult(
            False,
            0.0,
            f"the quote is {len(needle)} characters after normalisation; at least "
            f"{min_chars} are needed to identify a location unambiguously",
        )

    haystack = normalize(source)
    if not haystack:
        return AnchorResult(False, 0.0, "the parsed source is empty")

    at = haystack.find(needle)
    if at != -1:
        return AnchorResult(True, 1.0, "found verbatim", at, haystack[at : at + len(needle)])

    best_score, best_at = _best_window(needle, haystack)
    matched = haystack[best_at : best_at + len(needle)] if best_at is not None else None
    if best_score >= threshold:
        # Similarity is the wrong instrument for digits: a long quote with one
        # falsified number still scores ~98%, which is precisely the fabrication
        # this check exists to catch. Numbers must be identical or it is not the
        # same sentence, however close it reads.
        wanted, found = _numbers(needle), _numbers(matched or "")
        if wanted != found:
            return AnchorResult(
                False,
                best_score,
                f"the numbers do not match the source: quoted {wanted}, source has "
                f"{found}. Copy the values exactly as printed.",
                best_at,
                matched,
            )
        return AnchorResult(
            True,
            best_score,
            f"found with {best_score:.0%} similarity (parser differences)",
            best_at,
            matched,
        )
    return AnchorResult(
        False,
        best_score,
        f"not found in the source (best match {best_score:.0%}, below {threshold:.0%}). "
        "Quote the document verbatim — do not paraphrase, translate or reconstruct.",
        best_at,
        matched,
    )


def verify_across(
    quote: str,
    sources: dict[str, str],
    *,
    threshold: float = DEFAULT_THRESHOLD,
    min_chars: int = MIN_QUOTE_CHARS,
) -> tuple[Optional[str], AnchorResult]:
    """Find *quote* among several parsed files, returning which one holds it.

    A paper is often an article plus its supporting information, and a fact may
    be stated in either. Searching all of them and *recording which one matched*
    keeps the provenance specific: "supporting information, page 3" rather than
    an anonymous "somewhere in the submission".

    On failure the best near-miss across all sources is returned, so the reason
    still names what the source actually says.
    """
    if not sources:
        return None, AnchorResult(False, 0.0, "the workspace has no parsed source yet")

    best_id, best = None, AnchorResult(False, 0.0, "the parsed source is empty")
    for source_id, text in sources.items():
        result = verify_quote(quote, text, threshold=threshold, min_chars=min_chars)
        if result.verified:
            return source_id, result
        if result.score > best.score or best_id is None:
            best_id, best = source_id, result
    return None, best


_NUMBER = re.compile(r"\d+(?:\.\d+)?")


def _numbers(text: str) -> list[str]:
    """The numeric tokens of *text*, with trailing zeros normalised.

    ``0.50`` and ``0.5`` are the same measurement written differently, but
    ``333`` and ``353`` are not the same number.
    """
    out = []
    for token in _NUMBER.findall(text):
        if "." in token:
            token = token.rstrip("0").rstrip(".") or "0"
        out.append(token.lstrip("0") or "0")
    return out


def _best_window(needle: str, haystack: str) -> tuple[float, Optional[int]]:
    """Best similarity of *needle* against any same-length window of *haystack*.

    Scanning every offset is O(len(haystack) · len(needle)) and far too slow for
    a whole paper, so candidate offsets are proposed by a rare anchor word and
    only those windows are scored.
    """
    n = len(needle)
    candidates = _candidate_offsets(needle, haystack)
    if not candidates:
        return 0.0, None

    matcher = SequenceMatcher(autojunk=False)
    matcher.set_seq2(needle)
    best_score, best_at = 0.0, None
    for start in candidates:
        window = haystack[max(0, start) : max(0, start) + n]
        matcher.set_seq1(window)
        # real_quick_ratio/quick_ratio are cheap upper bounds on ratio().
        if matcher.real_quick_ratio() <= best_score or matcher.quick_ratio() <= best_score:
            continue
        score = matcher.ratio()
        if score > best_score:
            best_score, best_at = score, max(0, start)
    return best_score, best_at


def _candidate_offsets(needle: str, haystack: str, *, limit: int = 64) -> list[int]:
    """Offsets worth scoring, found via the rarest long word of the quote."""
    words = [w for w in re.findall(r"[a-z0-9][a-z0-9.,-]{4,}", needle)]
    if not words:
        return [0] if len(haystack) >= len(needle) else []

    # The rarest word gives the fewest, most promising candidate windows.
    rarest = min(words, key=lambda w: haystack.count(w) or 10**9)
    if haystack.count(rarest) == 0:
        return []
    offset_in_needle = needle.find(rarest)

    offsets, at = [], haystack.find(rarest)
    while at != -1 and len(offsets) < limit:
        offsets.append(at - offset_in_needle)
        at = haystack.find(rarest, at + 1)
    return offsets
