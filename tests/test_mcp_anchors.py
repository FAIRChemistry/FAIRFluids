"""Anchor verification: is this claim actually in the paper?

These are the tests that decide whether the whole extraction pipeline can be
trusted, so they are written as attacks: paraphrase, altered number, invented
sentence, quote too short to identify anything.
"""

from __future__ import annotations

import pytest

from fairfluids.mcp.anchors import normalize, verify_quote

SOURCE = """
2.1. Materials. Choline chloride (ChCl, mass fraction purity 0.98) and
glycerol (0.995) were purchased from Sigma-Aldrich and dried under vac-
uum at 333 K for 48 h before use. The water content was determined by
Karl Fischer titration to be below 0.05 wt %.

2.3. Apparatus. Densities were measured with an Anton Paar DMA 4500 M
vibrating-tube densimeter with a combined standard uncertainty of
5e-5 g cm-3.
"""


# --- what must verify -------------------------------------------------------


@pytest.mark.parametrize(
    "quote",
    [
        "were purchased from Sigma-Aldrich",
        "The water content was determined by Karl Fischer titration",
        # the source hyphenates "vac-\nuum" across a line break
        "dried under vacuum at 333 K for 48 h before use",
        "Anton Paar DMA 4500 M vibrating-tube densimeter",
    ],
    ids=["plain", "across-lines", "de-hyphenated", "instrument"],
)
def test_quotes_present_in_the_source_verify(quote):
    assert verify_quote(quote, SOURCE).verified


def test_typographic_differences_do_not_matter():
    # em dash, curly quotes, ligature, doubled spaces — none carry meaning
    assert verify_quote("purchased from Sigma–Aldrich  and dried", SOURCE).verified


# --- what must not ----------------------------------------------------------


def test_paraphrase_is_refused():
    result = verify_quote(
        "the chemicals were dried in vacuo at sixty degrees for two days", SOURCE
    )
    assert not result.verified
    assert "not found" in result.reason


def test_invented_sentence_is_refused():
    result = verify_quote(
        "The mixtures were sonicated for 30 minutes prior to measurement", SOURCE
    )
    assert not result.verified


def test_an_altered_number_is_refused_even_though_the_text_matches():
    # The sharp case: 353 instead of 333 leaves ~98% character similarity, so a
    # similarity threshold alone would wave it through. Numbers must be exact.
    result = verify_quote("dried under vacuum at 353 K for 48 h before use", SOURCE)
    assert not result.verified
    assert "numbers do not match" in result.reason
    assert result.score > 0.95, "the point is that it is textually very close"


def test_an_altered_purity_is_refused():
    result = verify_quote("Choline chloride (ChCl, mass fraction purity 0.88)", SOURCE)
    assert not result.verified
    assert "numbers do not match" in result.reason


def test_trailing_zeros_are_not_an_alteration():
    # 0.980 and 0.98 are the same measurement written differently.
    assert verify_quote("mass fraction purity 0.980) and glycerol", SOURCE).verified


def test_a_quote_too_short_to_locate_is_refused():
    result = verify_quote("glycerol", SOURCE)
    assert not result.verified
    assert "characters" in result.reason


def test_an_empty_quote_is_refused():
    assert not verify_quote("   ", SOURCE).verified


def test_nothing_verifies_against_an_empty_source():
    assert not verify_quote("Anton Paar DMA 4500 M densimeter", "").verified


# --- the report is usable ---------------------------------------------------


def test_a_failure_shows_what_the_source_actually_says():
    result = verify_quote("dried under vacuum at 353 K for 48 h before use", SOURCE)
    assert result.matched_text and "333" in result.matched_text


def test_normalize_keeps_meaning_and_drops_typography():
    assert normalize("Anton  Paar\nDMA 4500 M") == "anton paar dma 4500 m"
    assert normalize("vac-\nuum") == "vacuum"
    assert normalize("ﬁltered") == "filtered"
    # digits and words survive untouched
    assert "0.98" in normalize("purity 0.98")


# ---------------------------------------------------------------------------
# What MinerU does to numbers in tables
# ---------------------------------------------------------------------------


def test_a_number_spaced_out_by_the_formula_recogniser_is_readable_again():
    # MinerU runs table cells through a formula recogniser, which returns LaTeX
    # even for ordinary numbers. Left alone the whole column reads as missing.
    from fairfluids.mcp.parse import clean_latex

    assert clean_latex(r"$4 1 6 . 0 \pm 2 . 4$") == "416.0 ± 2.4"
    assert clean_latex(r"$2 4 . 0 \pm 0 . 5$") == "24.0 ± 0.5"


def test_latex_spacing_in_a_unit_header_is_space_not_punctuation():
    # MinerU 4 writes unit headers with \; and ~ between the factors.
    from fairfluids.mcp.parse import clean_latex

    header = r"$1 0 ^ { - 3 } \; d / \mathrm { k g } \; \mathrm { m } ^ { - 3 }$"
    assert clean_latex(header) == "10 ^ - 3 d / k g m ^ - 3"
    assert clean_latex(r"$\mathrm { { u / m ~ s ^ { - 1 } } }$") == "u / m s ^ - 1"
    assert clean_latex(r"$a \, b \! c \: d$") == "a b c d"


def test_digits_are_only_joined_inside_math_mode():
    # Inside $…$ whitespace separates LaTeX tokens and carries no meaning.
    # Outside it, a space between two numbers separates two numbers, and
    # closing that gap would invent a value.
    from fairfluids.mcp.parse import clean_latex

    assert clean_latex("10 20") == "10 20"
    assert clean_latex("1.3486 ± 0.0003") == "1.3486 ± 0.0003"
    assert clean_latex("3.17 @30℃") == "3.17 @30℃"


def test_decoding_a_cell_never_changes_its_digits():
    # Joining is a decoding step, not a correction: the digits that come out
    # must be the digits that went in, in the same order.
    from fairfluids.mcp.parse import clean_latex

    for raw in (r"$6 6 2 . 0 \pm 9 . 9$", r"$1 . 2 5 3 3$", "1.1371 ± 0.0005"):
        assert [c for c in clean_latex(raw) if c.isdigit()] == [
            c for c in raw if c.isdigit()
        ]


def test_greek_letters_survive_a_header():
    from fairfluids.mcp.parse import clean_latex

    assert clean_latex(r"$\rho / g \mathrm { c m } ^ { - 3 }$").startswith("ρ")
    assert "σ" in clean_latex(r"$\sigma / \mathrm { m } S \mathrm { c m } ^ { - 1 }$")
