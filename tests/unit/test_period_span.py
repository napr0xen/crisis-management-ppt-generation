"""A date_period value over 8 words is narrowed to the one period expression it holds."""

import pytest

from doc_intel.mapping.engine import _period_span, resolve
from tests.unit.test_mapping_engine import DOCS, _cand, _ext, _hit
from tests.unit.test_slot_types import _typed


@pytest.mark.parametrize(
    "text, span",
    [
        (
            "Scorecard reviewed for the period 1 January-30 September by the board.",
            "1 January-30 September",
        ),
        ("Results for Q3 2025 were presented to all of the regional leads.", "Q3 2025"),
        ("The plan covers 2024-2026 and is reviewed by the steering board.", "2024-2026"),
        ("Savings for the FY2025 programme were reported to the whole board.", "FY2025"),
        ("Between March 2024 and the end of the year nothing else was said.", "March 2024"),
    ],
)
def test_one_period_is_found(text, span):
    assert _period_span(text) == span


@pytest.mark.parametrize(
    "text",
    [
        "Q1 2025 was weak but Q2 2025 recovered across all of the regions.",
        "No period is written here at all, just words.",
    ],
)
def test_none_or_several_periods_find_none(text):
    assert _period_span(text) is None


def test_a_long_period_value_is_narrowed_and_verified_as_that_span():
    passage = (
        "The scorecard covers performance for the period 1 January-30 September across all sites."
    )
    hit = _hit(passage)
    field = _typed("text", "date_period")
    out = resolve(field, [hit], _ext(_cand(passage, (hit, passage))), DOCS)
    assert out.value == "1 January-30 September" and out.status == "populated"


def test_a_long_value_with_two_periods_is_still_rejected():
    passage = "Q1 2025 was weak but Q2 2025 recovered across all of the regions."
    hit = _hit(passage)
    out = resolve(_typed("text", "date_period"), [hit], _ext(_cand(passage, (hit, passage))), DOCS)
    assert out.status == "missing"


def test_a_long_value_with_a_date_but_no_period_cue_stays_rejected():
    passage = "Published on 3 March 2025 by the board for review today"
    hit = _hit(passage)
    out = resolve(_typed("text", "date_period"), [hit], _ext(_cand(passage, (hit, passage))), DOCS)
    assert out.status == "missing"


def test_a_cue_word_narrows_the_value():
    passage = "Results checked for the 1 January-30 September reporting window"
    hit = _hit(passage)
    out = resolve(_typed("text", "date_period"), [hit], _ext(_cand(passage, (hit, passage))), DOCS)
    assert out.value == "1 January-30 September"
