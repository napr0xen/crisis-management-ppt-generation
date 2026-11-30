"""Phase 39: an agenda slot the sources never state is filled from the deck's own headings."""

import uuid

import pytest

from doc_intel.mapping.engine import _missing, template_agenda
from doc_intel.templates.schemas import Constraints, IRField

DOCS = [uuid.uuid4()]


def _f(fid, label, context, mode="extractive", slide=2, fit=None):
    return IRField(
        field_id=fid,
        anchor_id=f"pptx:s{slide}:{fid}",
        section_path=[f"Slide {slide}", "Text"],
        label=label,
        description="d",
        expected_type="text",
        required=True,
        write_mode="replace_token",
        constraints=Constraints(token=f"[{label}]"),
        context=context,
        mode=mode,
        fit_chars=fit,
    )


def _deck(fit=None):
    agenda = _f("agenda_description", "Agenda description", "Agenda", "synthesis", fit=fit)
    heads = ["Executive Summary", "Spend Overview", "Risks & Decisions"]
    cards = [_f(f"d{n}", f"Short description {n}", h, "synthesis") for n, h in enumerate(heads, 1)]
    return [agenda, *cards, _f("t", "Title", "Executive Summary", slide=3)]


def _missing_all(fields):
    return {f.field_id: _missing(f, "not_found_by_llm", DOCS) for f in fields}


def test_a_missing_agenda_takes_the_slide_headings_as_a_template_partial():
    fields = _deck()
    results = _missing_all(fields)
    template_agenda(fields, results)
    r = results["agenda_description"]
    assert (r.status, r.provenance, r.evidence) == ("partial", "template", [])
    assert r.value == "Executive Summary · Spend Overview · Risks & Decisions"
    assert results["d1"].status == "missing"  # a section's own description is never made up


def test_the_agenda_keeps_whole_headings_that_fit_its_box():
    fields = _deck(fit=35)
    results = _missing_all(fields)
    template_agenda(fields, results)
    assert results["agenda_description"].value == "Executive Summary · Spend Overview"


@pytest.mark.parametrize("label, context", [("Summary", "Overview"), ("Agenda", None)])
def test_no_agenda_word_or_fewer_than_two_headings_leaves_it_missing(label, context):
    agenda = _f("a", label, context, "synthesis")
    fields = [agenda, _f("b", "B", "Spend")] if context else [agenda]
    results = _missing_all(fields)
    template_agenda(fields, results)
    assert results["a"].status == "missing"


def test_an_agenda_the_user_cleared_stays_cleared():
    fields = _deck()
    results = _missing_all(fields)
    results["agenda_description"] = results["agenda_description"].model_copy(
        update={"provenance": "user"}
    )
    template_agenda(fields, results)
    assert results["agenda_description"].status == "missing"


def _card_pair(n, caption):
    value = _f(f"value_{n}", f"Value {n}", caption, slide=3).model_copy(
        update={"card": f"1.{n}", "constraints": Constraints(token=f"[Value {n}]")}
    )
    cap = _f(f"cap_{n}", caption, None, slide=3).model_copy(update={"card": f"1.{n}"})
    return [value, cap]


def test_a_missing_card_caption_takes_its_template_label():
    from doc_intel.mapping.engine import template_captions

    fields = _card_pair(1, "Total spend") + _card_pair(2, "Savings delivered")
    results = _missing_all(fields)
    results["cap_2"] = results["cap_2"].model_copy(update={"provenance": "user"})
    template_captions(fields, results)
    r = results["cap_1"]
    assert (r.status, r.value, r.provenance) == ("partial", "Total spend", "template")
    assert results["value_1"].status == "missing"  # the figure itself is never the template's
    assert results["cap_2"].status == "missing"  # a user-cleared caption stays cleared


def test_only_a_template_result_may_be_partial_without_evidence():
    from doc_intel.mapping.schemas import FieldMappingResult

    base = {
        "field_id": "f",
        "status": "partial",
        "value": "x",
        "evidence": [],
        "confidence": 0.5,
        "missing_reason": "insufficient_evidence",
        "checked_documents": DOCS,
        "conflict_details": None,
    }
    FieldMappingResult.model_validate({**base, "provenance": "template"})
    for prov in ("rag", "user"):
        with pytest.raises(ValueError):
            FieldMappingResult.model_validate({**base, "provenance": prov})
