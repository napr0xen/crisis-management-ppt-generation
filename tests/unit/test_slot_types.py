"""Universal slot types: inference at IR build time, constraint injection, verifier gate."""

import json

import pytest

from doc_intel.core.config import get_settings
from doc_intel.mapping.engine import _rejection, map_field
from doc_intel.mapping.extractor import _batch_spec, extract
from doc_intel.mapping.schemas import Evidence
from doc_intel.templates.ir_builder import SLOT_FORMAT, build_ir, slot_type
from doc_intel.templates.schemas import AnchorMap
from tests.fakes import FakeLLM
from tests.unit.test_ir_builder import TID, _anchor, _field, _reply
from tests.unit.test_mapping_engine import CTX, DOCS, FakeRetriever, _cand, _hit
from tests.unit.test_mapping_engine import _field as _slot

HIT = _hit("Highest outflow was in March 2024, when $1,250.00 left the account.")


def _typed(expected_type="text", kind=None):
    return _slot(expected_type).model_copy(update={"slot_type": kind})


@pytest.mark.parametrize(
    "expected, llm_choice, want",
    [
        ("text", "date_period", "date_period"),
        ("paragraphs", "entity_name", "entity_name"),
        ("bullet_list", "boolean", "boolean"),
        ("text", "currency", "free_text"),  # a typed kind is not a text slot's to choose
        ("text", None, "free_text"),
        ("currency", "entity_name", "currency"),
        ("percent", None, "percentage"),
        ("number", "number_count", "number_count"),
        # any other number (a rating, a ratio) is not told it is a whole count
        ("number", "free_text", None),
        ("number", None, None),
        ("date", None, "date_period"),
        ("table", "entity_name", None),
        ("chart", None, None),
    ],
)
def test_slot_type_inference(expected, llm_choice, want):
    assert slot_type(_typed(expected, llm_choice)) == want


async def test_build_ir_sets_slot_type():
    amap = AnchorMap(format="pptx", anchors=[_anchor("a1", tokens=["{{t}}"])])
    draft = _field("a", "a1", "replace_token", token="{{t}}").model_copy(
        update={"slot_type": "date_period"}
    )
    ir = await build_ir(FakeLLM(_reply(draft)), amap, TID)
    assert ir.fields[0].slot_type == "date_period"
    plain = _field("a", "a1", "replace_token", token="{{t}}")
    ir = await build_ir(FakeLLM(_reply(plain)), amap, TID)
    assert ir.fields[0].slot_type == "free_text"


async def test_extract_prompt_carries_the_constraint_line():
    reply = json.dumps({"candidates": [], "not_found": True, "incomplete": False})
    llm = FakeLLM(reply, reply)
    await extract(llm, _typed("text", "date_period"), [HIT])
    await extract(llm, _typed("currency"), [HIT])  # an old IR: derived from expected_type
    first, second = (c[0][1]["content"] for c in llm.calls)
    assert SLOT_FORMAT["date_period"] in first and '"slot_type":"date_period"' in first
    assert SLOT_FORMAT["currency"] in second


def test_batch_spec_carries_the_constraint_line():
    (slot,) = _batch_spec([_typed("text", "entity_name")])["slots"]
    assert slot["slot_type"] == "entity_name" and slot["format"] == SLOT_FORMAT["entity_name"]
    (free,) = _batch_spec([_typed("text")])["slots"]
    assert "format" not in free


def _reject(kind, value):
    evidence = [
        Evidence(
            document_id=HIT.document_id,
            chunk_id=HIT.chunk_id,
            filename=HIT.filename,
            page_number=HIT.page_number,
            section_heading=HIT.section_heading,
            quote=HIT.text[:30],
        )
    ]
    return _rejection(_typed("text", kind), [HIT], value, evidence)


@pytest.mark.parametrize(
    "kind, value",
    [
        ("date_period", "$1,250.00"),
        ("date_period", "1,250.00"),
        ("date_period", "125"),
        ("entity_name", "$1,250.00"),
        ("entity_name", "1,250.00"),
    ],
)
def test_amount_in_a_text_slot_is_rejected(kind, value):
    code, note = _reject(kind, value)
    assert code == "slot_type_mismatch"
    assert value in note and SLOT_FORMAT[kind] in note


@pytest.mark.parametrize(
    "kind, value",
    [
        ("date_period", "March 2024"),
        ("date_period", "2024-03-31"),
        ("date_period", "2024"),
        ("entity_name", "Acme Ltd"),
        ("entity_name", "Route 66 Diner"),
        ("entity_name", "4410 2231"),  # an id or account number is a name, not an amount
        ("free_text", "$1,250.00"),
    ],
)
def test_matching_values_pass_the_slot_type_gate(kind, value):
    result = _reject(kind, value)
    assert result is None or result[0] != "slot_type_mismatch"


@pytest.fixture
def escalation(monkeypatch):
    monkeypatch.setenv("THINK_ON_ESCALATION", "true")
    get_settings.cache_clear()
    yield
    monkeypatch.undo()
    get_settings.cache_clear()


async def test_amount_for_a_date_period_slot_is_corrected_then_populated(escalation):
    field = _typed("text", "date_period")
    wrong = json.dumps(
        {
            "candidates": [_cand("$1,250.00", (HIT, "$1,250.00 left the account"))],
            "not_found": False,
            "incomplete": False,
        }
    )
    right = json.dumps(
        {
            "candidates": [_cand("March 2024", (HIT, "Highest outflow was in March 2024"))],
            "not_found": False,
            "incomplete": False,
        }
    )
    llm = FakeLLM(wrong, right)
    result = await map_field(CTX, field, DOCS, FakeRetriever([HIT]), llm)
    assert result.status == "populated" and result.value == "March 2024"
    assert SLOT_FORMAT["date_period"] in llm.calls[1][0][-1]["content"]


@pytest.mark.parametrize(
    "quote, stale",
    [
        ("An earlier cover page described the review as Q2 2026 - procurement dashboard.", True),
        ("August snapshot for comparison only: coverage 84.7% in Q2 2026.", True),
        ("The draft label Q2 2026 was superseded when the window moved.", True),
        ("This bundle covers Q2 2026 for the procurement dashboard.", False),
    ],
)
def test_a_text_value_quoted_only_as_superseded_is_rejected(quote, stale):
    ev = Evidence(
        document_id=HIT.document_id,
        chunk_id=HIT.chunk_id,
        filename=HIT.filename,
        page_number=HIT.page_number,
        section_heading=HIT.section_heading,
        quote=quote,
    )
    got = _rejection(_typed("text", "date_period"), [HIT], "Q2 2026", [ev])
    assert (got is not None and got[0] == "stale_marked") is stale


FILLER = " ".join(f"word{i}" for i in range(20))


@pytest.mark.parametrize(
    "text, stale",
    [
        ("An earlier cover page circulated by the PMO described the review as “Q2 2026”.", True),
        ("Un borrador anterior describió la revisión como “Q2 2026”.", False),  # ES: no marker
        ("A draft cover was dropped. The review is described as “Q2 2026”.", False),
        (f"An earlier cover said {FILLER} and then described the review as “Q2 2026”.", False),
        ("Resumen\nThe review is “Q2 2026”. An earlier cover said the review is “Q1 2026”.", False),
    ],
)
def test_a_stale_marker_before_the_quote_in_its_sentence_rejects_a_text_value(text, stale):
    hit = HIT.model_copy(update={"text": text})
    quote = "“Q2 2026”"
    ev = Evidence(
        document_id=hit.document_id,
        chunk_id=hit.chunk_id,
        filename=hit.filename,
        page_number=hit.page_number,
        section_heading=hit.section_heading,
        quote=quote,
    )
    got = _rejection(_typed("text", "date_period"), [hit], "Q2 2026", [ev])
    assert (got is not None and got[0] == "stale_marked") is stale


@pytest.mark.parametrize(
    "text, quote, stale",
    [
        ("An earlier cover described the review as Q2 2026 here.", "Q2 2026 here", True),
        ("Earlier this year, the board named Acme Holdings as lead.", "Acme Holdings", False),
        ("Draft view; the board named Acme Holdings as lead.", "Acme Holdings", False),
        ("It is a draft. The board named Acme Holdings as lead.", "Acme Holdings", False),
        ("Elsewhere the board named Acme Holdings as lead.", "Acme Holdings, a draft", True),
        ("Elsewhere the board named Acme Holdings as lead.", "Acme Holdings", False),
    ],
)
def test_the_stale_marker_must_sit_in_the_quotes_own_clause(text, quote, stale):
    from doc_intel.mapping.engine import _stale_marked

    hit = HIT.model_copy(update={"text": text})
    ev = Evidence(
        document_id=hit.document_id,
        chunk_id=hit.chunk_id,
        filename=hit.filename,
        page_number=hit.page_number,
        section_heading=hit.section_heading,
        quote=quote,
    )
    assert _stale_marked([hit], ev) is stale  # a quote not in its chunk: quote-only rule


def test_a_long_text_value_is_never_rejected_as_stale():
    ev = Evidence(
        document_id=HIT.document_id,
        chunk_id=HIT.chunk_id,
        filename=HIT.filename,
        page_number=HIT.page_number,
        section_heading=HIT.section_heading,
        quote="As noted earlier, the team renegotiated the freight lanes with two carriers.",
    )
    value = "As noted earlier, the team renegotiated the freight lanes with two carriers."
    assert _rejection(_typed("text", "free_text"), [HIT], value, [ev]) is None


def test_a_typed_value_is_never_rejected_as_stale():
    ev = Evidence(
        document_id=HIT.document_id,
        chunk_id=HIT.chunk_id,
        filename=HIT.filename,
        page_number=HIT.page_number,
        section_heading=HIT.section_heading,
        quote="Previous balance: 444,132.10 (earlier statement)",
    )
    got = _rejection(_typed("currency", None), [HIT], "444,132.10", [ev])
    assert got is None or got[0] != "stale_marked"


def _ev(quote):
    return Evidence(
        document_id=HIT.document_id,
        chunk_id=HIT.chunk_id,
        filename=HIT.filename,
        page_number=HIT.page_number,
        section_heading=HIT.section_heading,
        quote=quote,
    )


@pytest.mark.parametrize("kind, value", [("entity_name", "Caja Norte"), ("date_period", "Q2 2026")])
def test_a_name_or_period_must_be_copied_from_its_quote(kind, value):
    other = "Highest outflow was in March 2024, when funds left the account."
    got = _rejection(_typed("text", kind), [HIT], value, [_ev(other)])
    assert got is not None and got[0] == "value_not_in_quote" and "exactly" in got[1]
    quote = f"Statement issued by {value} for the account."
    assert _rejection(_typed("text", kind), [HIT], value, [_ev(quote)]) is None


@pytest.mark.parametrize(
    "kind, value, bad",
    [
        ("date_period", " ".join(["weight"] * 15), True),
        ("date_period", "first quarter of the 2026 reporting year", False),  # 7 words
        (
            "entity_name",
            "The Regional Procurement and Supply Chain Operations Office of the North",
            False,
        ),
        ("entity_name", " ".join(["alpha"] * 13), True),
    ],
)
def test_a_sentence_is_not_a_period_or_a_name(kind, value, bad):
    from doc_intel.mapping.engine import _slot_mismatch

    assert (_slot_mismatch(_typed("text", kind), value) is not None) is bad
