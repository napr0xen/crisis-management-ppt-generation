"""Tiered quote verification (Phase 36): exact, then formatting-insensitive (`loose_span`), then a
slot-aware anchor fallback (`anchored_span`). Every tier returns text copied from the chunk, so a
stored quote is always verbatim source text; an invented number never verifies."""

import json

import pytest

from doc_intel.mapping import engine
from doc_intel.mapping.engine import map_field
from doc_intel.mapping.verifier import anchored_span, loose_span
from doc_intel.templates.schemas import Constraints, IRField
from tests.fakes import FakeLLM
from tests.unit.test_mapping_engine import CTX, DOCS, FakeRetriever, _hit
from tests.unit.test_slot_rules import _ext
from tests.unit.test_synthesis import _synth

CHUNK = (
    "| Measure | Threshold | Final Sep run |\n| --- | --- | --- |\n"
    "| **On-time delivery** | 95.0% min | 91.2% |\n"
    "Benefits accepted in the tracker: AED 3.84m against a plan of AED 3.50m.\n"
    "The control forum rated price inflation amber/medium and the vendor lock-in red/high."
)


@pytest.mark.parametrize(
    ("quote", "span"),
    [
        # Markdown pipes and emphasis dropped
        ("On-time delivery 95.0% min 91.2%", "On-time delivery** | 95.0% min | 91.2%"),
        # currency and magnitude spacing
        ("AED3.84m against a plan of AED 3.50 m", "AED 3.84m against a plan of AED 3.50m"),
        # case, dashes and punctuation
        (
            "benefits accepted in the tracker — AED 3.84m",
            "Benefits accepted in the tracker: AED 3.84m",
        ),
    ],
)
def test_tier2_matches_formatting_differences_and_returns_the_source_text(quote, span):
    assert loose_span(CHUNK, quote) == span


@pytest.mark.parametrize(
    "quote",
    [
        "AED 3.85m against a plan of AED 3.50m",  # a different number
        "On-time delivery 95.0% min 912%",  # 91.2 is not 912
        "price inflation red/high",  # words the chunk does not have in that order
        "3.84m",  # too short to cite
    ],
)
def test_tier2_never_matches_changed_content(quote):
    assert loose_span(CHUNK, quote) is None


def test_tier2_keeps_two_numbers_apart():
    assert loose_span("Lead time 10-12 weeks for spares.", "lead time 1012 weeks") is None
    assert loose_span("Lead time 10-12 weeks for spares.", "lead time 10 12 weeks") == (
        "Lead time 10-12 weeks"
    )


@pytest.mark.parametrize(
    ("value", "quote", "span"),
    [
        # a synthesized label around the right figures: the source line is cited instead
        (
            "AED 3.84m",
            "Savings delivered: AED 3.84m vs target AED 3.50m",
            "Benefits accepted in the tracker: AED 3.84m against a plan of AED 3.50m.",
        ),
        # a level word the model restated
        (
            "Medium",
            "Price inflation risk level: Medium",
            "The control forum rated price inflation amber/medium and the vendor lock-in red/high.",
        ),
        # a table row the model wrote as prose
        (
            "91.2%",
            "On-time delivery final run was 91.2%",
            "| **On-time delivery** | 95.0% min | 91.2% |",
        ),
    ],
)
def test_tier3_cites_the_source_line_that_states_the_value_and_the_quote_anchors(
    value, quote, span
):
    assert anchored_span(CHUNK, value, quote) == span


@pytest.mark.parametrize(
    ("value", "quote"),
    [
        ("AED 4.10m", "Savings delivered: AED 4.10m vs target AED 3.50m"),  # invented number
        ("AED 3.84m", "Savings delivered: AED 3.84m"),  # its anchors are nowhere in the chunk
        ("Low", "Price inflation risk level: Low"),  # a level the chunk never states
        ("Medium", "Supplier insolvency exposure: Medium"),  # anchors point nowhere
        ("AED 3.84m", "x" * 2000),  # a quote too long to be a citation
    ],
)
def test_tier3_rejects_values_or_anchors_the_chunk_does_not_state(value, quote):
    assert anchored_span(CHUNK, value, quote) is None


def test_tier3_matches_a_value_word_only_as_a_whole_word():
    text = "The vendor lock-in exposure is rated highly by the forum."
    assert anchored_span(text, "High", "vendor lock-in exposure rated High") is None


def test_tier3_without_anchors_needs_one_unambiguous_line():
    assert anchored_span("Spend 58.6m in total.\nPlan 60.1m.", "AED 58.6m", "AED 58.6m") == (
        "Spend 58.6m in total."
    )
    text = "Spend 58.6m in total.\nThe plan was 58.6m as well."
    assert anchored_span(text, "AED 58.6m", "AED 58.6m total") == "Spend 58.6m in total."
    assert anchored_span(text, "AED 58.6m", "AED 58.6m") is None


# ---- through the engine: the stored quote is the source's text, Tier 3 is at most partial ------


def _slot(label, fit=None, etype="text", slot_type=None, description=None):
    return IRField(
        field_id="f",
        anchor_id="pptx:s1:sp4",
        section_path=["Slide 1"],
        label=label,
        description=description or f"The {label}.",
        expected_type=etype,
        required=True,
        write_mode="replace_token",
        constraints=Constraints(token="[X]"),
        fit_chars=fit,
        slot_type=slot_type,
    )


TIER2 = {
    "depot": ("| **Lead time** | 14 weeks |", "Lead time 14 weeks", "14 weeks"),
    "clinic": ("Waiting list:  312 patients (March).", "waiting list 312 patients", "312 patients"),
}


@pytest.mark.parametrize("name", TIER2)
async def test_a_reformatted_quote_verifies_and_stores_the_source_span(name):
    text, quote, value = TIER2[name]
    hit = _hit(text)
    llm = FakeLLM(_ext((value, [(hit, quote)])))
    r = await map_field(CTX, _slot("Value"), DOCS, FakeRetriever([hit]), llm)
    assert (r.status, r.value) == ("populated", value)
    [e] = r.evidence
    assert e.quote != quote and e.quote in text and e.chunk_id == hit.chunk_id


TIER3 = {
    "museum": (
        "Attendance closed the season at 48,200 visitors against a goal of 45,000.",
        "48,200 visitors",
        "Season attendance: 48,200 visitors vs goal 45,000",
    ),
    "depot": (
        "The audit rated flood exposure amber/medium for the east depot.",
        "Medium",
        "Flood exposure level: Medium",
    ),
}


@pytest.mark.parametrize("name", TIER3)
async def test_a_short_slot_synthesized_quote_is_cited_by_its_source_line_and_partial(name):
    text, value, quote = TIER3[name]
    hit = _hit(text)
    llm = FakeLLM(_ext((value, [(hit, quote)])))
    r = await map_field(CTX, _slot("Level", fit=16), DOCS, FakeRetriever([hit]), llm)
    assert (r.status, r.value, r.missing_reason) == ("partial", value, "insufficient_evidence")
    assert [e.quote for e in r.evidence] == [text]


@pytest.mark.parametrize("name", TIER3)
async def test_tier3_never_backs_an_invented_value(name):
    text, _, _ = TIER3[name]
    hit = _hit(text)
    llm = FakeLLM(_ext(("51,900 visitors", [(hit, "Season attendance: 51,900 visitors")])))
    r = await map_field(CTX, _slot("Level", fit=16), DOCS, FakeRetriever([hit]), llm)
    assert (r.status, r.missing_reason) == ("missing", "evidence_failed_verification")


def test_only_figure_level_label_and_row_slots_are_structured():
    assert engine._structured(_slot("Total", etype="number"))
    assert engine._structured(_slot("Chart", etype="chart"))
    assert engine._structured(_slot("Risk level", slot_type="entity_name"))
    assert engine._structured(_slot("Value", fit=10))
    assert not engine._structured(_slot("Insight", fit=120))
    assert not engine._structured(_slot("Notes"))  # unknown size: not assumed short
    assert not engine._structured(_slot("Points", fit=10, etype="bullet_list"))
    assert not engine._short(_slot("Value", fit=10), "x" * 41)


# ---- the escalation circuit breaker -------------------------------------------------------------


def test_the_breaker_opens_after_max_futile_escalations_in_a_row(monkeypatch):
    token = engine._FUTILE.set([0])
    try:
        for _ in range(4):
            assert engine._escalation_skip([_slot("Insight", fit=120)], "conflict", False) is None
            engine._log_escalation("f", "conflict", "missing", "missing", 0.0, None)
        assert engine._escalation_skip([_slot("Insight", fit=120)], "conflict", False) == (
            "circuit_open"
        )
        engine._FUTILE.get()[0] = 3
        engine._log_escalation("f", "conflict", "missing", "partial", 0.0, None)  # one success
        assert engine._FUTILE.get() == [0]
        engine._log_escalation("t", "missing_column", "partial", "partial", 0.0, None, True)
        assert engine._FUTILE.get() == [0]  # a group that filled more cells helped
        engine._log_escalation("t", "missing_column", "partial", "partial", 0.0, None, False)
        assert engine._FUTILE.get() == [1]
        monkeypatch.setenv("THINK_ESCALATION_MAX_FUTILE", "0")
        engine.get_settings.cache_clear()
        engine._FUTILE.get()[0] = 99
        assert engine._escalation_skip([_slot("Insight", fit=120)], "conflict", False) is None
    finally:
        engine._FUTILE.reset(token)
        monkeypatch.delenv("THINK_ESCALATION_MAX_FUTILE", raising=False)
        engine.get_settings.cache_clear()


def test_structured_slots_skip_only_unfixable_verification_failures():
    number = [_slot("Total", etype="number")]
    assert engine._escalation_skip(number, "verification_failed", True) == "structured_slot"
    assert engine._escalation_skip(number, "verification_failed", False) is None  # wrong row etc.
    assert engine._escalation_skip(number, "high_score_miss", True) is None
    prose = [_slot("Insight", fit=120)]
    assert engine._escalation_skip(prose, "verification_failed", True) is None
    assert engine._think_budget(number) == engine.STRUCTURED_THINK_TOKENS
    assert engine._think_budget(prose) == engine.get_settings().think_escalation_max_tokens


# ---- contact boilerplate never fills a slot that does not ask for it ----------------------------

CONTACT = {
    "museum": (
        "Visitor services: Dana Holt, front desk. Email: dana.holt@museum.example, ext. 2418.",
        "dana.holt@museum.example",
        "Dana Holt runs the visitor services front desk",
    ),
    "depot": (
        "Depot office line +1 (555) 201-7788, open 7am to 3pm. Fleet is 42 buses.",
        "+1 (555) 201-7788",
        "The depot office is open 7am to 3pm",
    ),
}


@pytest.mark.parametrize("name", CONTACT)
async def test_contact_details_are_rejected_for_a_slot_that_does_not_ask_for_them(name):
    text, value, _ = CONTACT[name]
    hit = _hit(text)
    llm = FakeLLM(_ext((value, [(hit, text)])), _ext((value, [(hit, text)])))
    r = await map_field(CTX, _slot("Key insight", fit=30), DOCS, FakeRetriever([hit]), llm)
    assert r.status == "missing"
    llm = FakeLLM(_ext((value, [(hit, text)])))
    asked = _slot("Contact", fit=30, description="Contact details of the owner.")
    assert (await map_field(CTX, asked, DOCS, FakeRetriever([hit]), llm)).status == "populated"


@pytest.mark.parametrize("name", CONTACT)
async def test_a_synthesized_item_backed_only_by_contact_lines_is_dropped(name):
    text, _, item = CONTACT[name]
    hit = _hit(text)
    first = json.dumps({"candidates": [], "not_found": True, "incomplete": False})
    synth = _synth((item, hit, text))
    llm = FakeLLM(first, synth)
    f = _slot("Insight 3", fit=120)
    r = await map_field(CTX, f, DOCS, FakeRetriever([hit]), llm)
    assert (r.status, r.missing_reason) == ("missing", "not_found_by_llm")


# ---- one figure never fills a tile's value and its caption --------------------------------------

FIGURES = {
    "museum": ("The Dinosaur Hall welcomed 4,210 visitors in March.", ["4,210", "4,210 visitors"]),
    "depot": ("Savings accepted: AED 3.84m against a plan of AED 3.50m.", ["3.84m", "AED 3.84m"]),
}


@pytest.mark.parametrize("name", FIGURES)
async def test_a_tile_caption_restating_its_value_in_another_form_is_dropped(name):
    from tests.unit.test_row_groups import _records_reply
    from tests.unit.test_slot_records import _tiles

    sentence, cells = FIGURES[name]
    hit = _hit(sentence)
    fields = _tiles([("Value", "text"), ("Caption", "text")], cards=2)
    reply = _records_reply([(1, cells, [(hit, sentence)])])
    out = await engine.map_fields(CTX, fields, DOCS, FakeRetriever([hit]), FakeLLM(reply))
    assert out["c1_0"].value == cells[0]
    assert (out["c1_1"].status, out["c1_1"].missing_reason) == (
        "missing",
        "evidence_failed_verification",
    )


def test_a_contract_extension_is_no_contact_detail():
    f = _slot("Renewal term", fit=30)
    assert not engine._off_topic_contact(f, ["Extension 12 months"])
    assert not engine._off_topic_contact(f, ["contract extension 24, from 01/01/2026"])
    assert engine._off_topic_contact(f, ["Office extension: 2418"])
    assert engine._off_topic_contact(f, ["call ext. 2418"])


def test_tier2_matches_only_on_word_boundaries():
    assert loose_span("Total 15m revenue booked in Q3.", "5m revenue booked") is None
    assert (
        loose_span("Total 15m revenue booked in Q3.", "15m revenue booked") == "15m revenue booked"
    )


def test_a_signed_space_grouped_number_is_no_phone():
    f = _slot("Variance", fit=30)
    assert not engine._off_topic_contact(f, ["+1 234 567"])
    assert engine._off_topic_contact(f, ["+1 (555) 201-7788"])


SAME = {
    "museum": [
        ("The Dinosaur Hall welcomed 4,210 visitors.", ["Dinosaur Hall", "4,210"]),
        ("The Maritime Gallery welcomed 4,210 visitors.", ["Maritime Gallery", "4,210 visitors"]),
        ("The Textile Room welcomed 980 visitors.", ["Textile Room", "980"]),
    ],
    "depot": [
        ("Savings accepted: AED 3.84m in Q3.", ["Savings accepted", "AED 3.84m"]),
        ("Spend under contract: AED 3.84m in Q3.", ["Spend under contract", "3.84m"]),
        ("Open pipeline: AED 24.8m in Q3.", ["Open pipeline", "AED 24.8m"]),
    ],
    "levels": [  # a level word is no figure: two cards may share it
        ("Flood exposure rated Medium.", ["Flood exposure", "Medium"]),
        ("Fire exposure rated Medium.", ["Fire exposure", "Medium"]),
        ("Theft exposure rated Low.", ["Theft exposure", "Low"]),
    ],
}


@pytest.mark.parametrize("name", SAME)
async def test_one_figure_in_the_same_slot_of_two_cards_is_partial_never_picked(name):
    from tests.unit.test_row_groups import _records_reply
    from tests.unit.test_slot_records import _tiles

    cards = SAME[name]
    hit = _hit("\n".join(s for s, _ in cards))
    fields = _tiles([("Name", "text"), ("Value", "text")], cards=3)
    reply = _records_reply([(m, c, [(hit, s)]) for m, (s, c) in enumerate(cards, 1)])
    out = await engine.map_fields(CTX, fields, DOCS, FakeRetriever([hit]), FakeLLM(reply))
    figure = ["partial", "partial", "populated"] if name != "levels" else ["populated"] * 3
    assert [out[f"c{m}_1"].status for m in (1, 2, 3)] == figure
    assert {out[f"c{m}_0"].status for m in (1, 2, 3)} == {"populated"}  # the names differ
