"""Phase 37: a template's status key evaluated from a row's verified Target and Actual cells."""

import uuid

from doc_intel.mapping.engine import computed_statuses
from doc_intel.mapping.schemas import Evidence, FieldMappingResult
from doc_intel.templates.ir_builder import status_key, status_rules
from doc_intel.templates.schemas import Anchor, Constraints, IRField, StatusBand, StatusRule

KEY = "Status key:  On track ≥ target   ·   At risk within 5%   ·   Off track > 5% from target"
BANDS = [
    StatusBand(label="On track", test="meets"),
    StatusBand(label="At risk", test="within", pct=5.0),
    StatusBand(label="Off track", test="beyond", pct=5.0),
]


def test_a_status_key_parses_into_its_bands_and_reference():
    assert status_key(KEY) == ("target", BANDS)
    assert status_key("Green: meets goal; Amber: within 10%; Red: more than 10% off goal") == (
        "goal",
        [
            StatusBand(label="Green", test="meets"),
            StatusBand(label="Amber", test="within", pct=10.0),
            StatusBand(label="Red", test="beyond", pct=10.0),
        ],
    )


def test_text_that_is_no_status_key_is_none():
    assert status_key("Savings & KPIs") is None
    assert status_key("Delivery rose 5% within the quarter.") is None
    assert status_key("At risk within 5% · Off track > 5% from target") is None  # no meets band


def _cell(fid, r, c, etype, header, unit="pptx:s5:sp6"):
    return IRField(
        field_id=fid,
        anchor_id=f"{unit}:r{r}c{c}",
        section_path=["Slide 5"],
        label=fid,
        description="d",
        expected_type=etype,
        required=True,
        write_mode="fill_cell",
        constraints=Constraints(),
        context=f"KPIs / Row {r} / {header}",
    )


ROW = [
    _cell("t1", 1, 1, "number", "Target"),
    _cell("a1", 1, 2, "number", "Actual"),
    _cell("s1", 1, 3, "text", "Status"),
]


def _legend(text=KEY, slide=5):
    return Anchor(
        anchor_id=f"pptx:s{slide}:sp5",
        kind="shape_text",
        path=[f"Slide {slide}"],
        text=text,
        tokens=[],
        is_placeholder=False,
    )


def test_the_rule_attaches_to_the_text_cell_of_a_row_with_target_and_actual():
    out = {f.field_id: f for f in status_rules(ROW, [_legend()])}
    assert out["s1"].status_rule == StatusRule(target="t1", actual="a1", bands=BANDS)
    assert out["t1"].status_rule is None and out["a1"].status_rule is None


def test_no_rule_without_a_key_on_the_same_slide_or_a_target_column():
    assert all(f.status_rule is None for f in status_rules(ROW, [_legend(slide=6)]))
    assert all(f.status_rule is None for f in status_rules(ROW, [_legend("Status key: n/a")]))
    goal = [f.model_copy(update={"context": f.context.replace("Target", "Plan")}) for f in ROW]
    assert all(f.status_rule is None for f in status_rules(goal, [_legend()]))


DOC = uuid.uuid4()


def _res(fid, value, quote, status="populated"):
    ev = [
        Evidence(
            document_id=DOC,
            chunk_id=uuid.uuid4(),
            filename="s.docx",
            page_number=None,
            section_heading=None,
            quote=quote,
        )
        for _ in [quote]
        if status != "missing"
    ]
    return FieldMappingResult(
        field_id=fid,
        status=status,
        value=value,
        evidence=ev,
        confidence=0.9,
        missing_reason=None if status == "populated" else "insufficient_evidence",
        checked_documents=[DOC],
        conflict_details=None,
        provenance="rag",
    )


RULED = status_rules(ROW, [_legend()])


def _run(target, actual, status=None):
    results = {"t1": target, "a1": actual, "s1": status or _res("s1", None, "", "missing")}
    computed_statuses(RULED, results)
    return results["s1"]


def test_meeting_a_minimum_is_the_meets_band_and_populated_with_both_quotes():
    out = _run(_res("t1", 3.5, "| Benefits | AED 3.50m minimum |"), _res("a1", 3.84, "AED 3.84m"))
    assert (out.value, out.status) == ("On track", "populated")
    assert [e.quote for e in out.evidence] == ["| Benefits | AED 3.50m minimum |", "AED 3.84m"]


def test_a_maximum_flips_the_comparison_and_the_gap_picks_the_band():
    over = _run(_res("t1", 12, "12.0 days maximum"), _res("a1", 13.6, "13.6 days"))
    assert (over.value, over.status) == ("Off track", "populated")  # 13.3% over a ceiling
    near = _run(_res("t1", 85, "85.0% minimum"), _res("a1", 82.4, "Actual 82.4%"))
    assert (near.value, near.status) == ("At risk", "populated")  # 3.1% short
    under = _run(_res("t1", 5, "5.0% maximum"), _res("a1", 4.1, "Actual 4.1%"))
    assert under.value == "On track"


def test_no_stated_direction_reads_the_key_literally_and_is_partial():
    out = _run(_res("t1", 95, "Target 95"), _res("a1", 91.2, "Actual 91.2"))
    assert (out.value, out.status) == ("At risk", "partial")


def test_an_unverified_operand_or_a_stated_status_is_never_computed():
    missing = _res("a1", None, "", "missing")
    assert _run(_res("t1", 95, "95% minimum"), missing).status == "missing"
    weak = _res("a1", 91.2, "Actual 91.2%", "partial")
    assert _run(_res("t1", 95, "95% minimum"), weak).status == "missing"
    stated = _res("s1", "Amber", "Status: Amber")
    kept = _run(_res("t1", 95, "95% minimum"), _res("a1", 91.2, "Actual 91.2%"), stated)
    assert (kept.value, kept.status) == ("Amber", "populated")
    zero = _run(_res("t1", 0, "0 maximum"), _res("a1", 2, "Actual 2"))
    assert zero.status == "missing"  # a gap against a zero target has no percentage


# ---- Phase 37: a number the quotes state once per slot is no role collision ---------------------
def _count(fid, label):
    return IRField(
        field_id=fid,
        anchor_id=f"pptx:s7:{fid}",
        section_path=["Slide 7", "Sourcing Pipeline"],
        label=label,
        description="d",
        expected_type="number",
        required=True,
        write_mode="replace_token",
        constraints=Constraints(token=f"[{label}]"),
    )


STAGES = [_count("req", "Requirement"), _count("ev", "Evaluation"), _count("aw", "Award")]
TRACKER = "requirement shaped 3 AED 3.1m review 3 AED 4.9m awaiting award 3 AED 5.2m"


async def test_a_count_stated_once_per_slot_skips_the_role_check():
    from doc_intel.mapping.engine import _check_slot_roles
    from tests.fakes import FakeLLM

    results = {f.field_id: _res(f.field_id, 3, TRACKER) for f in STAGES}
    llm = FakeLLM()
    assert await _check_slot_roles(llm, STAGES, results, {}) == {}
    assert llm.calls == [] and {r.status for r in results.values()} == {"populated"}


async def test_a_number_stated_once_for_several_slots_is_still_role_checked():
    import json

    from doc_intel.mapping.engine import _check_slot_roles
    from tests.fakes import FakeLLM

    once = "Three requirements are open, 3 in total."  # the digit appears once
    results = {f.field_id: _res(f.field_id, 3, once) for f in STAGES}
    llm = FakeLLM(json.dumps({"about": "open requirements", "slots": [1]}))
    rejected = await _check_slot_roles(llm, STAGES, results, {})
    assert len(llm.calls) == 1 and set(rejected) == {"ev", "aw"}


def test_minutes_or_a_most_word_never_reads_as_a_limit_direction():
    mins = _run(_res("t1", 30, "Response within 30 min"), _res("a1", 25, "Actual 25 min"))
    assert mins.status == "partial"  # no direction stated: literal and partial, never populated
    most = _run(_res("t1", 12, "12.0 days, the most cited"), _res("a1", 13.6, "13.6 days"))
    assert most.status == "partial"
    phrase = _run(_res("t1", 12, "at most 12 days"), _res("a1", 13.6, "13.6 days"))
    assert (phrase.value, phrase.status) == ("Off track", "populated")


def test_a_status_rule_needs_exactly_one_meets_band():
    import pytest
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        StatusRule(target="t", actual="a", bands=BANDS[1:])


def test_a_conflict_or_a_user_set_operand_is_never_resolved_as_populated():
    conflict = _res("s1", None, "", "missing").model_copy(update={"status": "conflict"})
    kept = _run(_res("t1", 95, "95% minimum"), _res("a1", 91.2, "Actual 91.2%"), conflict)
    assert kept.status == "conflict"
    user = _res("t1", 95, "95% minimum").model_copy(update={"provenance": "user", "evidence": []})
    out = _run(user, _res("a1", 91.2, "Actual 91.2%"))
    assert (out.value, out.status) == ("At risk", "partial")


# ---- Phase 37: keyed table rows: one stated figure, one cell; one source row, one template row ---
def _row(r):
    return [_cell(f"t{r}", r, 1, "number", "Target"), _cell(f"a{r}", r, 2, "number", "Actual")]


def test_one_figure_in_two_cells_of_a_row_is_partial_unless_stated_twice():
    from doc_intel.mapping.engine import _keyed_rows

    fields = _row(1)
    line = "| Contract coverage | 85.0% minimum | 82.4% |"
    results = {"t1": _res("t1", 82.4, line), "a1": _res("a1", 82.4, line)}
    _keyed_rows(fields, results)
    assert {r.status for r in results.values()} == {"partial"}
    twice = "Target 82.4 and actual 82.4 this month."
    results = {"t1": _res("t1", 82.4, twice), "a1": _res("a1", 82.4, twice)}
    _keyed_rows(fields, results)
    assert {r.status for r in results.values()} == {"populated"}


def test_two_template_rows_citing_one_source_row_are_partial():
    from doc_intel.mapping.engine import _keyed_rows

    fields = _row(1) + _row(5) + _row(3)
    line = "| Benefits accepted | AED 3.50m minimum | AED 3.84m |"
    other = "| Off-PO invoices | 5.0% maximum | 6.8% |"

    def cited(fid, value, quote, row_id):
        r = _res(fid, value, quote)
        ev = r.evidence[0].model_copy(update={"row_id": row_id})
        return r.model_copy(update={"evidence": [ev]})

    results = {
        "t1": cited("t1", 3.5, line, "T1-R1"),
        "a1": cited("a1", 3.84, line, "T1-R1"),
        "t5": cited("t5", 3.5, line, "T1-R1"),  # row 5 copies row 1's source row, one cell only
        "a5": cited("a5", 6.8, other, "T1-R5"),
        "t3": cited("t3", 5.0, other, "T1-R5"),
        "a3": cited("a3", 6.8, other, "T1-R5"),
    }
    _keyed_rows(fields, results)
    assert {k: results[k].status for k in results} == dict.fromkeys(results, "partial")
    ok = {k: cited(k, results[k].value, line, "T1-R1") for k in ("t1", "a1")}
    _keyed_rows(_row(1), ok)
    assert {r.status for r in ok.values()} == {"populated"}


def test_two_rows_of_a_table_with_the_same_values_are_partial():
    from doc_intel.mapping.engine import _keyed_rows

    fields = _row(1) + _row(5) + _row(3)
    line = "| Benefits accepted | AED 3.50m minimum | AED 3.84m |"
    results = {
        "t1": _res("t1", 3.5, line),
        "a1": _res("a1", 3.84, "The signed register now totals AED 3.84m."),
        "t5": _res("t5", 3.5, line),
        "a5": _res("a5", 3.84, line),
        "t3": _res("t3", 12, "| Cycle | 12.0 days maximum | 13.6 days |"),
        "a3": _res("a3", 13.6, "| Cycle | 12.0 days maximum | 13.6 days |"),
    }
    _keyed_rows(fields, results)
    assert [results[k].status for k in ("t1", "a1", "t5", "a5", "t3", "a3")] == [
        "partial",
        "partial",
        "partial",
        "partial",
        "populated",
        "populated",
    ]


def test_a_cell_holding_another_columns_number_of_its_cited_row_is_partial():
    from doc_intel.mapping.engine import _keyed_rows

    fields = _row(2)
    line = "| Eligible spend matched to a contract | 85.0% minimum | 82.4% |"
    results = {"t2": _res("t2", 82.4, line), "a2": _res("a2", None, "", "missing")}
    _keyed_rows(fields, results)
    assert results["t2"].status == "partial"  # 82.4 is the row's 2nd number, t2 the 1st cell
    ok = {"t2": _res("t2", 85, line), "a2": _res("a2", 82.4, line)}
    _keyed_rows(fields, ok)
    assert {r.status for r in ok.values()} == {"populated"}
    prose = {"t2": _res("t2", 82.4, "The final signed-contract match is 82.4%.")}
    prose["a2"] = _res("a2", None, "", "missing")
    _keyed_rows(fields, prose)
    assert prose["t2"].status == "populated"  # not a table row: no column to compare
