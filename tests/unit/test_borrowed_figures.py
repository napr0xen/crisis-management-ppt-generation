"""One figure in slots naming different items: kept only where its quoted line names the item."""

import uuid

import pytest

from doc_intel.mapping.engine import _borrowed_figures, _target_as_figure
from doc_intel.mapping.schemas import Evidence, FieldMappingResult
from doc_intel.templates.schemas import Constraints, IRField, StatusBand, StatusRule

DOC = uuid.uuid4()


def field(fid, anchor, context, etype="text"):
    return IRField(
        card=None if ":r" in anchor or context == "Amount" else "1",
        field_id=fid,
        anchor_id=anchor,
        label=fid,
        description=fid,
        context=context,
        expected_type=etype,
        constraints=Constraints(),
        required=True,
        write_mode="replace_text",
        section_path=["Slide 3"],
        mode="extractive",
    )


def res(fid, value, quote, status="populated"):
    evidence = [
        Evidence(
            document_id=DOC,
            chunk_id=uuid.uuid4(),
            filename="s.docx",
            page_number=None,
            section_heading=None,
            quote=quote,
        )
    ]
    return FieldMappingResult(
        field_id=fid,
        status=status,
        value=value,
        evidence=evidence,
        confidence=0.9,
        missing_reason=None,
        checked_documents=[DOC],
        conflict_details=None,
        provenance="rag",
    )


def run(slots):
    fields = [
        field(fid, anchor, context, "text" if isinstance(value, str) else "number")
        for fid, anchor, context, value, _ in slots
    ]
    results = {fid: res(fid, value, quote) for fid, _, _, value, quote in slots}
    _borrowed_figures(fields, results)
    return {fid: r.status for fid, r in results.items()}


CARD = [
    (
        "AED 2.8m",
        "- Realised savings reached AED 2.8m against a target of AED 2.5m.",
        "Savings delivered",
        "| KPI | Target | Actual |\n| Cost savings | AED 2.5m | AED 2.8m |",
        "PR-to-PO cycle time",
    ),
    ("42", "Beds occupied: 42.", "Occupied beds", "Beds occupied: 42.", "Theatre sessions"),
    ("7.5%", "Staff turnover was 7.5%.", "Turnover", "Staff turnover was 7.5%.", "Absence rate"),
]


@pytest.mark.parametrize("value, own, named, other, unnamed", CARD)
def test_a_card_whose_item_its_quoted_line_never_names_loses_the_borrowed_figure(
    value, own, named, other, unnamed
):
    out = run(
        [
            ("v1", "pptx:s3:sp1", named, value, own),
            ("v2", "pptx:s3:sp2", unnamed, value, other),
        ]
    )
    assert out == {"v1": "populated", "v2": "missing"}


def test_a_table_column_keeps_only_the_row_its_quote_names():
    line = "Realised savings reached AED 2.8m against a target of AED 2.5m."
    out = run(
        [
            ("a1", "pptx:s5:sp6:r1c2", "KPIs / Cost savings (YTD) / Actual", 2.8, line),
            ("a3", "pptx:s5:sp6:r3c2", "KPIs / PR-to-PO cycle time / Actual", 2.8, line),
            ("a6", "pptx:s5:sp6:r6c2", "KPIs / Invoice first-pass match / Actual", 2.8, line),
        ]
    )
    assert out == {"a1": "populated", "a3": "missing", "a6": "missing"}


@pytest.mark.parametrize(
    "slots",
    [
        # nothing names any item: which slot is right is unknown, left to the other guards
        [
            ("a", "pptx:s3:sp1", "Alpha", "12", "The figure was 12."),
            ("b", "pptx:s3:sp2", "Beta", "12", "The figure was 12."),
        ],
        # both lines name their own item: two measures may share a value
        [
            ("a", "pptx:s3:sp1", "Open cases", "12", "Open cases: 12."),
            ("b", "pptx:s3:sp2", "Closed cases", "12", "Closed cases: 12."),
        ],
        # different figures are no collision
        [
            ("a", "pptx:s3:sp1", "Open cases", "12", "Open cases: 12."),
            ("b", "pptx:s3:sp2", "Theatre sessions", "9", "Nine rooms, 9 in use."),
        ],
        # one item shown twice (same context) may repeat its figure
        [
            ("a", "pptx:s3:sp1", "Total spend", "5m", "Total spend was 5m."),
            ("b", "pptx:s4:sp1", "Total spend", "5m", "It came to 5m."),
        ],
    ],
)
def test_no_borrowing_is_assumed(slots):
    assert set(run(slots).values()) == {"populated"}


@pytest.mark.parametrize(
    "slots",
    [
        # a reworded stage whose count merely equals another's: its line is nobody else's
        [
            ("r", "pptx:s7:sp1", "Pipeline / Requirement", "3", "requirement being shaped 3"),
            ("e", "pptx:s7:sp2", "Pipeline / Evaluation", "3", "technical review 3"),
        ],
        # a record grid's column cell ("Amount") is no card: it names no item
        [
            ("o", "pptx:s2:sp1", "Opening balance", 444.1, "Previous balance: 444.1"),
            ("p", "pptx:s2:sp2", "Amount", 444.1, "Previous balance: 444.1"),
        ],
    ],
)
def test_a_coinciding_count_or_a_grid_cell_is_not_borrowing(slots):
    assert set(run(slots).values()) == {"populated"}


LINE = "| Spend under contract | 85.0% | 81.7% |"


def target_card(card_value, card_context="Spend under contract", card_quote=LINE):
    rule = StatusRule(
        target="t",
        actual="a",
        bands=[
            StatusBand(label="On track", test="meets"),
            StatusBand(label="Off track", test="beyond", pct=0),
        ],
    )
    fields = [
        field("v", "pptx:s3:sp1", card_context),
        field("t", "pptx:s5:sp6:r1c1", "KPIs / Contract spend / Target", "number"),
        field("a", "pptx:s5:sp6:r1c2", "KPIs / Contract spend / Actual", "number"),
        field("s", "pptx:s5:sp6:r1c3", "KPIs / Contract spend / Status").model_copy(
            update={"status_rule": rule}
        ),
    ]
    results = {
        "v": res("v", card_value, card_quote),
        "t": res("t", 85, LINE),
        "a": res("a", 81.7, LINE),
        "s": res("s", "At risk", LINE, "partial"),
    }
    _target_as_figure(fields, results)
    return results["v"].status


def test_a_card_showing_the_rows_target_from_the_rows_own_line_is_missing():
    assert target_card("85.0%") == "missing"


@pytest.mark.parametrize(
    "args",
    [
        ("81.7%",),  # the actual
        ("85.0%", "Coverage target"),  # the card asks for the target
        ("85.0%", "Audit score", "Audit score was 85.0%."),  # same number, another line
    ],
)
def test_other_figures_stay(args):
    assert target_card(*args) == "populated"


@pytest.mark.parametrize(
    "slots",
    [
        # several numbers give no single figure: two such values are not "the same figure"
        [
            ("p", "pptx:s1:sp1", "Reporting period", "Q3 2024", "Reporting period: Q3 2024"),
            ("n", "pptx:s1:sp2", "Next review", "15 Jan 2025", "Board on 15 Jan 2025 closes."),
        ],
        # a function word is not a name, in English or Spanish
        [
            ("c", "pptx:s3:sp1", "Cost per case", "45", "Cost per case was 45."),
            ("r", "pptx:s3:sp2", "Response time", "45", "Crews arrived within 45 min per call."),
        ],
        [
            ("c", "pptx:s3:sp1", "Coste por caso", "45", "Coste por caso: 45."),
            ("r", "pptx:s3:sp2", "Tiempo de respuesta", "45", "Llegaron en 45 min por llamada."),
        ],
    ],
)
def test_unrelated_values_and_function_words_borrow_nothing(slots):
    assert set(run(slots).values()) == {"populated"}


@pytest.mark.parametrize("context", ["Meta de cobertura", "Budget", "Plan", "Objetivo anual"])
def test_a_card_asking_for_the_target_in_other_words_keeps_it(context):
    assert target_card("85.0%", context) == "populated"
