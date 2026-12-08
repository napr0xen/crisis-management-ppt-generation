"""Phase 39: repeated cards and numbered list rows get one passage-assignment call before
extraction; passages go 1-to-1 to rows, contested ones to none, and a row is extracted from its
own passages only (`passage_taken` guards the rest)."""

import json

from doc_intel.llm.prompts import load_prompt
from doc_intel.mapping import engine
from doc_intel.mapping.engine import (
    _assignment_sets,
    _passage_taken,
    _passages,
    _skip_lead_ins,
    _valid_assignment,
    map_fields,
)
from doc_intel.mapping.schemas import LLMAssignment, LLMAssignments
from tests.fakes import FakeLLM
from tests.unit.test_mapping_engine import CTX, DOCS, FakeRetriever, _hit
from tests.unit.test_row_groups import _records_reply, _slot, _slot_grid

P1 = "Inverter cards have 11 days of usable cover."
P2 = "Mitigation is dual sourcing from two vendors."
P3 = "Copper input quotes are 8-12% above April levels."
P4 = "Mitigation is a six month fixed price contract."


def _cards(**kw):
    return [
        _slot(
            f"{k}_{n}",
            f"[{t} {n}]",
            unit="pptx:s8",
            label=f"{name} {t.lower()}",
            card=f"1.{n}",
            context=name,
            **kw,
        )
        for n, name in ((1, "Supply continuity"), (2, "Price inflation"))
        for k, t in (("risk", "Risk"), ("fix", "Mitigation"))
    ]


def _assign(*rows):
    return json.dumps({"assign": [{"n": n, "p": p} for n, p in rows]})


def test_passages_split_rows_sentences_and_drop_short_duplicate_ones():
    hit = _hit(f"{P1} {P2} Ok.\n| Region North | Total spend 4.2m |\n{P1}")
    out = [p.text for p in _passages([hit])]
    assert out == [P1, P2, "| Region North | Total spend 4.2m |"]
    assert all(p.chunk_id == hit.chunk_id for p in _passages([hit]))


def test_passages_are_capped(monkeypatch):
    hit = _hit(
        " ".join(
            f"Sentence number {i} says something useful." for i in range(engine._MAX_PASSAGES + 20)
        )
    )
    assert len(_passages([hit])) == engine._MAX_PASSAGES


def test_assignment_sets_take_tile_sets_and_lists_not_synthesis_or_single_rows():
    lst = _slot_grid([("Key message", "text")], 3)
    assert [len(s) for s in _assignment_sets([*_cards(), *lst])] == [2, 3]
    synth = [f.model_copy(update={"mode": "synthesis"}) for f in _cards()]
    assert _assignment_sets(synth) == []
    assert _assignment_sets(_cards()[:2]) == []
    assert _assignment_sets(_slot_grid([("Key message", "table")], 3)) == []


def test_valid_assignment_drops_contested_and_out_of_range():
    reply = LLMAssignments(
        assign=[
            LLMAssignment(n=1, p=[1, 2, 9]),
            LLMAssignment(n=2, p=[2, 3]),
            LLMAssignment(n=7, p=[1]),
        ]
    )
    assert _valid_assignment(reply, 2, 3) == {1: [1], 2: [3]}


def test_passage_taken_demotes_a_quote_inside_another_rows_passage():
    cards = _cards()
    rows = [[cards[0], cards[1]], [cards[2], cards[3]]]
    hit = _hit(f"{P1} {P3}")
    out = {
        f.field_id: engine._missing(f, "not_found_by_llm", DOCS).model_copy(
            update={"status": "populated", "value": "x", "missing_reason": None}
        )
        for f in cards
    }
    out["risk_1"] = out["risk_1"].model_copy(update={"evidence": [engine._evidence_at(hit, P3)]})
    out["fix_1"] = out["fix_1"].model_copy(update={"evidence": [engine._evidence_at(hit, P1)]})
    _passage_taken([rows], {"risk_1": [P1], "risk_2": [P3]}, out)
    assert out["risk_1"].status == "missing"
    assert out["risk_1"].missing_reason == "evidence_failed_verification"
    assert out["fix_1"].status == "populated"


async def test_each_card_is_extracted_from_its_own_passages_only():
    hit = _hit(f"{P1} {P2} {P3} {P4}")
    r1 = _records_reply([(1, [P1, P2], [(hit, f"{P1} {P2}")])])
    r2 = _records_reply([(1, [P3, P4], [(hit, f"{P3} {P4}")])])
    this = json.dumps({"checks": [{"about": "risk", "belongs": "this"}]})
    llm = FakeLLM(_assign((1, [1, 2]), (2, [3, 4])), r1, this, r2, this)
    out = await map_fields(CTX, _cards(), DOCS, FakeRetriever([hit]), llm)
    assert llm.calls[0][0][0]["content"] == load_prompt("passage_assign")
    first, second = (c[0][1]["content"] for c in llm.calls[1:] if "Records" in c[0][1]["content"])
    assert P1 in first and P2 in first and P3 not in first and P4 not in first
    assert P3 in second and P1 not in second
    assert (out["risk_1"].status, out["risk_1"].value) == ("populated", P1)
    assert out["fix_2"].value == P4


async def test_an_empty_assignment_keeps_the_old_path():
    hit = _hit(f"{P1} {P2} {P3} {P4}")
    r1 = _records_reply([(1, [P1, P2], [(hit, f"{P1} {P2}")])])
    r2 = _records_reply([(1, [P3, P4], [(hit, f"{P3} {P4}")])])
    this = json.dumps({"checks": [{"about": "risk", "belongs": "this"}]})
    llm = FakeLLM('{"assign": []}', r1, this, r2, this)
    out = await map_fields(CTX, _cards(), DOCS, FakeRetriever([hit]), llm)
    assert out["risk_1"].value == P1 and out["risk_2"].value == P3
    assert P3 in llm.calls[1][0][1]["content"]  # unassigned: the whole chunk, as before


async def test_invalid_assignment_output_assigns_nothing():
    hit = _hit(f"{P1} {P2} {P3} {P4}")
    none = _records_reply([], not_found=True)
    llm = FakeLLM("not json", "not json", *[none] * 8)
    out = await map_fields(CTX, _cards(), DOCS, FakeRetriever([hit]), llm)
    assert out["risk_1"].status == "missing"


def test_a_period_ending_a_single_letter_token_does_not_split():
    text = "The final match is AED 45.6m, i.e. 82.4%. Next one here is long enough."
    out = [p.text for p in _passages([_hit(text)])]
    assert out == ["The final match is AED 45.6m, i.e. 82.4%.", "Next one here is long enough."]


def _list(n=3):
    return _slot_grid([("Decision", "text")], n)


async def test_list_rows_carry_no_context_and_follow_source_order():
    first = "First, approve the budget for the new depot build."
    second = "Second, delay the fleet renewal until next spring."
    hit = _hit(f"{first} {second}")
    fields = [f.model_copy(update={"context": "Key messages"}) for f in _list(2)]
    r1 = _records_reply([(1, [first], [(hit, first)])])
    r2 = _records_reply([(1, [second], [(hit, second)])])
    this = json.dumps({"checks": [{"about": "risk", "belongs": "this"}]})
    # the model swapped the rows: row 1 got the later passage
    llm = FakeLLM(_assign((1, [2]), (2, [1])), r1, this, r2, this)
    out = await map_fields(CTX, fields, DOCS, FakeRetriever([hit]), llm)
    spec = json.loads(llm.calls[0][0][1]["content"])
    assert all("context" not in r for r in spec["rows"]) and spec["heading"] == "Key messages"
    assert out["g1_0"].value == first and out["g2_0"].value == second


async def test_the_unit_title_is_sent_as_title_and_is_no_other_heading(monkeypatch):
    from tests.fakes import stub_field_mapping

    async def fake(ctx, f, document_ids, retriever, llm, *a, **k):
        return engine._missing(f, "not_found_by_llm", document_ids)

    stub_field_mapping(monkeypatch, fake)
    title = _slot("title", "[Headline]", unit="pptx:s8", label="Headline", context="Spend Overview")
    cards = _cards()
    hit = _hit(f"{P1} {P2} {P3} {P4}")
    siblings = {"Spend Overview": 1}
    fields = [title, *cards]
    monkeypatch.setattr(
        engine, "sibling_headings", lambda fs: {f.field_id: list(siblings) for f in fs}
    )
    retriever = FakeRetriever([hit])
    llm = FakeLLM(_assign((1, [1, 2]), (2, [3, 4])), *[_records_reply([], not_found=True)] * 6)
    await map_fields(CTX, fields, DOCS, retriever, llm)
    spec = json.loads(llm.calls[0][0][1]["content"])
    assert spec["title"] == "Spend Overview" and "other_headings" not in spec
    assert not retriever.calls[0][1].startswith("Spend Overview")  # no title in the query
    assert all("Spend Overview" not in c[0][1]["content"] for c in llm.calls[1:])


async def test_a_lone_row_record_returned_under_a_foreign_n_is_that_row():
    from doc_intel.mapping.extractor import extract_records

    hit = _hit(P1)
    group = [[_cards()[0]]]
    llm = FakeLLM(_records_reply([(3, [P1], [(hit, P1)])]))
    records = await extract_records(llm, group, [hit])
    assert [r.n for r in records.records] == [1]


def _gap_setup(fallback_quote):
    hit = _hit(f"{P1} {P2} {P3} {P4}")
    r1 = _records_reply([(1, [P1, ""], [(hit, P1)])])  # card 1's passages lack its mitigation
    fallback = _records_reply([(1, ["", fallback_quote], [(hit, fallback_quote)])])
    r2 = _records_reply([(1, [P3, P4], [(hit, f"{P3} {P4}")])])
    this = json.dumps({"checks": [{"about": "risk", "belongs": "this"}]})
    return hit, FakeLLM(
        _assign((1, [1]), (2, [3, 4])), r1, this, fallback, this, r2, this, *[r2, this] * 3
    )


async def test_an_assigned_rows_missing_cell_is_mapped_once_more_from_full_retrieval():
    hit, llm = _gap_setup(P2)
    out = await map_fields(CTX, _cards(), DOCS, FakeRetriever([hit]), llm)
    assert out["risk_1"].value == P1 and out["fix_1"].value == P2
    assert out["fix_1"].status == "populated"


async def test_a_fallback_quote_in_another_rows_passage_is_demoted(monkeypatch, capsys):
    async def no_roles(*a, **k):
        return {}

    monkeypatch.setattr(engine, "_check_slot_roles", no_roles)  # only the guard may demote it
    hit, llm = _gap_setup(P4)
    out = await map_fields(CTX, _cards(), DOCS, FakeRetriever([hit]), llm)
    assert out["risk_1"].value == P1 and out["fix_1"].status == "missing"
    assert out["fix_1"].missing_reason == "evidence_failed_verification"
    assert "passage_taken" in capsys.readouterr().out


async def test_an_assigned_row_with_every_cell_missing_is_mapped_by_the_old_path():
    hit = _hit(f"{P1} {P2} {P3} {P4}")
    none = _records_reply([], not_found=True)
    fallback = _records_reply([(1, [P1, P2], [(hit, f"{P1} {P2}")])])
    r2 = _records_reply([(1, [P3, P4], [(hit, f"{P3} {P4}")])])
    this = json.dumps({"checks": [{"about": "risk", "belongs": "this"}]})
    llm = FakeLLM(_assign((1, [1]), (2, [3, 4])), none, fallback, this, r2, this, *[r2, this] * 3)
    out = await map_fields(CTX, _cards(), DOCS, FakeRetriever([hit]), llm)
    assert out["risk_1"].value == P1 and out["fix_1"].value == P2


def test_a_short_quote_is_never_taken_from_another_row():
    cards = _cards()
    rows = [[cards[0], cards[1]], [cards[2], cards[3]]]
    hit = _hit("On track")
    out = {f.field_id: engine._missing(f, "not_found_by_llm", DOCS) for f in cards}
    out["risk_1"] = out["risk_1"].model_copy(
        update={"status": "populated", "evidence": [engine._evidence_at(hit, "On track")]}
    )
    _passage_taken([rows], {"risk_2": ["Delivery is On track for all lines."]}, out)
    assert out["risk_1"].status == "populated"


async def test_a_quote_spanning_two_merged_passages_is_demoted():
    hit = _hit(f"{P1} Filler text between the passages sits here. {P2} {P3} {P4}")
    cross = (
        f"{P1[10:]} {P2[:20]}"  # tail of passage 1 and head of passage 2, not adjacent in the chunk
    )
    r1 = _records_reply([(1, [cross, ""], [(hit, cross)])])
    this = json.dumps({"checks": [{"about": "risk", "belongs": "this"}]})
    none = _records_reply([], not_found=True)
    llm = FakeLLM(_assign((1, [1, 3]), (2, [4])), r1, this, *[none, this] * 5)
    out = await map_fields(CTX, _cards(), DOCS, FakeRetriever([hit]), llm)
    assert out["risk_1"].status == "missing"


async def test_unassigned_list_rows_regroup_without_the_assigned_ones():
    s = [
        "First, approve the budget for the new depot build.",
        "Second, delay the fleet renewal until next spring.",
        "Third, review supplier terms before the next audit.",
    ]
    hit = _hit(" ".join(s))
    this = json.dumps({"checks": [{"about": "risk", "belongs": "this"}]})
    recs = [_records_reply([(1, [x], [(hit, x)])]) for x in s]
    llm = FakeLLM(
        _assign((1, [1]), (2, [2])), recs[0], this, recs[1], this, recs[2], this, *[this] * 4
    )
    out = await map_fields(CTX, _list(3), DOCS, FakeRetriever([hit]), llm)
    last = [c[0][1]["content"] for c in llm.calls if "Records" in c[0][1]["content"]][-1]
    assert s[2] in last and out["g1_0"].value == s[0] and out["g2_0"].value == s[1]
    assert '"n":2' not in last.replace(" ", "")


async def test_the_fallback_maps_the_whole_row_and_only_missing_cells_take_it():
    hit = _hit(f"{P1} {P2} {P3} {P4}")
    r1 = _records_reply([(1, [P1, ""], [(hit, P1)])])
    fallback = _records_reply([(1, ["", P2], [(hit, P2)])])
    r2 = _records_reply([(1, [P3, P4], [(hit, f"{P3} {P4}")])])
    this = json.dumps({"checks": [{"about": "risk", "belongs": "this"}]})
    llm = FakeLLM(
        _assign((1, [1]), (2, [3, 4])), r1, this, fallback, this, r2, this, *[r2, this] * 3
    )
    out = await map_fields(CTX, _cards(), DOCS, FakeRetriever([hit]), llm)
    asked = [c[0][1]["content"] for c in llm.calls if "Records" in c[0][1]["content"]][1]
    assert "Supply continuity risk" in asked and "Supply continuity mitigation" in asked
    assert out["risk_1"].value == P1 and out["fix_1"].value == P2


async def test_a_list_of_free_text_rows_takes_prose_sentences_only():
    note = "| Target / plan at Sep close | 3.50 | Sep close |"
    s = [
        "First, approve the budget for the new depot build.",
        "Second, delay the fleet renewal until next spring.",
    ]
    hit = _hit(f"{note}\n{s[0]} {s[1]}")
    fields = [f.model_copy(update={"slot_type": "free_text"}) for f in _list(2)]
    llm = FakeLLM(_assign((1, [1]), (2, [2])), *[_records_reply([], not_found=True)] * 6)
    await map_fields(CTX, fields, DOCS, FakeRetriever([hit]), llm)
    spec = json.loads(llm.calls[0][0][1]["content"])
    assert [p["text"] for p in spec["passages"]] == s


def _own_passage_run(cells_1, quotes_1, assign_1=(1, 2)):
    hit = _hit(f"{P1} {P2} {P3} {P4}")
    r1 = _records_reply([(1, cells_1, [(hit, q) for q in quotes_1])])
    r2 = _records_reply([(1, [P3, P4], [(hit, f"{P3} {P4}")])])
    this = json.dumps({"checks": [{"about": "risk", "belongs": "this"}]})
    return hit, FakeLLM(
        _assign((1, list(assign_1)), (2, [3, 4])), r1, this, r2, this, *[r2, this] * 3
    )


async def test_a_verbatim_cell_from_two_own_passages_is_populated():
    hit, llm = _own_passage_run([P1, P2], [P1, P2])
    out = await map_fields(CTX, _cards(), DOCS, FakeRetriever([hit]), llm)
    assert (out["risk_1"].status, out["risk_1"].missing_reason) == ("populated", None)
    assert (out["fix_1"].status, out["fix_1"].value) == ("populated", P2)


async def test_a_value_that_is_no_whole_quote_stays_partial():
    hit, llm = _own_passage_run(["Inverter cards have 11 days", P2], [P1, P2])
    out = await map_fields(CTX, _cards(), DOCS, FakeRetriever([hit]), llm)
    assert out["risk_1"].status == "partial"


async def test_a_quote_outside_the_rows_own_passages_is_not_populated():
    hit, llm = _own_passage_run([P1, P2], [P1, P2], assign_1=(1,))
    out = await map_fields(CTX, _cards(), DOCS, FakeRetriever([hit]), llm)
    assert (
        out["fix_1"].status != "populated"
        or out["fix_1"].value != P2
        or out["fix_1"].evidence == []
    )


TABLE = (
    "Scoring table\n"
    "| Vendor | Price | Technical score | Total |\n"
    "| --- | --- | --- | --- |\n"
    "| Northwind Systems | 48,000 | 82 | 78 |\n"
    "| Fabrikam Works | 44,900 | 74 | 71 |\n"
    "Recommendation follows."
)


def test_a_table_row_passage_takes_its_header_line():
    row = "| Fabrikam Works | 44,900 | 74 | 71 |"
    assert engine._with_header(TABLE, row) == (
        "| Vendor | Price | Technical score | Total |\n" + row
    )


def test_a_header_line_or_prose_passage_is_unchanged():
    header = "| Vendor | Price | Technical score | Total |"
    assert engine._with_header(TABLE, header) == header
    assert engine._with_header(TABLE, "Recommendation follows.") == "Recommendation follows."


async def test_a_quote_over_the_injected_header_is_stored_as_the_chunks_own_lines():
    hit = _hit(TABLE)
    header = "| Vendor | Price | Technical score | Total |"
    north, fab = "| Northwind Systems | 48,000 | 82 | 78 |", "| Fabrikam Works | 44,900 | 74 | 71 |"
    joined = f"{header}\n{fab}"  # verbatim in the passage hit, not contiguous in the chunk
    r1 = _records_reply([(1, ["Fabrikam Works", "71"], [(hit, joined)])])
    r2 = _records_reply([(1, ["Northwind Systems", "78"], [(hit, north)])])
    this = json.dumps({"checks": [{"about": "risk", "belongs": "this"}]})
    llm = FakeLLM(_assign((1, [3]), (2, [2])), r1, this, r2, this, *[this] * 6)
    out = await map_fields(CTX, _cards(), DOCS, FakeRetriever([hit]), llm)
    quotes = [e.quote for e in out["risk_1"].evidence]
    assert out["risk_1"].status in ("populated", "partial") and quotes
    assert all(q in TABLE for q in quotes) and joined not in quotes


def test_a_pipe_block_without_a_separator_row_has_no_header():
    block = "Notes\n| Alpha line | 1 | 2 |\n| Beta line | 3 | 4 |\nEnd."
    assert engine._with_header(block, "| Beta line | 3 | 4 |") == "| Beta line | 3 | 4 |"


def _records_prompts(llm):
    return [c[0][1]["content"] for c in llm.calls if "Records" in c[0][1]["content"]]


async def test_a_numeric_row_gets_the_table_header_and_a_text_row_does_not():
    hit = _hit(TABLE)
    header = "| Vendor | Price | Technical score | Total |"
    north, fab = "| Northwind Systems | 48,000 | 82 | 78 |", "| Fabrikam Works | 44,900 | 74 | 71 |"
    this = json.dumps({"checks": [{"about": "risk", "belongs": "this"}]})
    scores = _slot_grid([("Total score", "number")], 2)
    r1 = _records_reply([(1, ["78"], [(hit, north)])])
    r2 = _records_reply([(1, ["71"], [(hit, fab)])])
    llm = FakeLLM(_assign((1, [2]), (2, [3])), r1, this, r2, this, *[this] * 6)
    out = await map_fields(CTX, scores, DOCS, FakeRetriever([hit]), llm)
    assert all(header in p for p in _records_prompts(llm)[:2])
    assert out["g2_0"].value == 71
    r1 = _records_reply([(1, ["Fabrikam Works", ""], [(hit, fab)])])
    r2 = _records_reply([(1, ["Northwind Systems", ""], [(hit, north)])])
    none = _records_reply([], not_found=True)
    llm = FakeLLM(_assign((1, [3]), (2, [2])), r1, this, none, this, r2, this, *[none, this] * 4)
    await map_fields(CTX, _cards(), DOCS, FakeRetriever([hit]), llm)
    assert header not in _records_prompts(llm)[0]


def test_a_lead_in_ending_in_a_colon_is_no_passage():
    hit = _hit(f"The Board is asked to approve the following actions:\n{P1} {P2}")
    assert [p.text for p in _passages([hit])] == [P1, P2]


def test_a_short_quote_of_a_typed_slot_is_never_taken_from_another_row():
    cards = [f.model_copy(update={"expected_type": "currency"}) for f in _cards()]
    rows = [[cards[0], cards[1]], [cards[2], cards[3]]]
    hit = _hit("Cost is AED 4.2m")
    out = {f.field_id: engine._missing(f, "not_found_by_llm", DOCS) for f in cards}
    out["risk_1"] = out["risk_1"].model_copy(
        update={"status": "populated", "evidence": [engine._evidence_at(hit, "AED 4.2m")]}
    )
    _passage_taken([rows], {"risk_2": ["Cost is AED 4.2m for the quarter."]}, out)
    assert out["risk_1"].status == "missing"


def test_passage_assign_prompt_states_the_lead_in_and_topic_rules():
    text = load_prompt("passage_assign")
    assert "merely introduces" in text and "different slide" in text


def test_a_typed_quote_matches_a_passage_on_token_boundaries_only():
    cards = [f.model_copy(update={"expected_type": "currency"}) for f in _cards()]
    rows = [[cards[0], cards[1]], [cards[2], cards[3]]]
    hit = _hit("4.2m cost a year")
    for theirs, gone in (("It was 14.2m cost a year.", False), ("It was 4.2m cost a year.", True)):
        out = {f.field_id: engine._missing(f, "not_found_by_llm", DOCS) for f in cards}
        out["risk_1"] = out["risk_1"].model_copy(
            update={"status": "populated", "evidence": [engine._evidence_at(hit, "4.2m cost")]}
        )
        _passage_taken([rows], {"risk_2": [theirs]}, out)
        assert (out["risk_1"].status == "missing") is gone


def test_an_assigned_ordinal_lead_in_is_swapped_for_the_ask_after_it():
    lead = "First, the authorised route for traction inverter control cards."
    ask = "The paper should be clear that AED 6.8m is the ceiling of a two-year framework."
    other = _hit("Second, the depot plant replacement. The request is a maximum of AED 3.2m.")
    ps = _passages([_hit(f"{lead} {ask}"), other])
    assert [p.text[:6] for p in ps] == ["First,", "The pa", "Second", "The re"]
    assert _skip_lead_ins({1: [1], 2: [3, 4], 3: [2]}, ps) == {1: [2], 2: [4], 3: [2]}
    short = _passages([_hit(f"{lead} The route is agreed by the whole board.")])
    assert _skip_lead_ins({1: [1]}, short) == {1: [1]}  # the next passage states no figure
    figure = _passages([_hit(f"First, approve AED 6.8m for the framework this year. {ask}")])
    assert _skip_lead_ins({1: [1]}, figure) == {1: [1]}  # it states a figure itself


def test_a_text_slot_rejects_the_owner_cell_of_a_row_that_states_the_action():
    from tests.unit.test_tiered_verification import _slot

    row = (
        "| Confirm cover policy and secure the OEM slot for the card family "
        "| Samir D'Souza, Fleet Engineering | 20 Nov 2026 |"
    )
    hit = _hit(row)
    owner = "Samir D'Souza, Fleet Engineering"
    ev = [engine._evidence_at(hit, f"{owner} | 20 Nov 2026")]
    action = _slot("Mitigation action 1")
    assert engine._rejection(action, [hit], owner, ev)[0] == "slot_rule"
    due = _slot("Owner and due date", description="Who owns the action and when it is due.")
    assert engine._rejection(due, [hit], owner, ev) is None
    statement = "Confirm cover policy and secure the OEM slot for the card family"
    first = [engine._evidence_at(hit, statement)]
    assert engine._rejection(action, [hit], statement, first) is None


def test_a_multi_cell_or_owner_value_is_never_promoted_to_populated():
    from tests.unit.test_tiered_verification import _slot

    row = (
        "| Confirm cover policy and secure the OEM slot "
        "| Samir D'Souza, Fleet Engineering | 20 Nov 2026 |"
    )
    hit = _hit(row)
    action = _slot("Mitigation action 1")

    def whole(value):
        r = engine._missing(action, "insufficient_evidence", DOCS).model_copy(
            update={
                "status": "partial",
                "value": value,
                "evidence": [engine._evidence_at(hit, value)],
            }
        )
        return engine._whole_passage_text(action, r, [engine.normalize(row)], [hit])

    assert not whole("Samir D'Souza, Fleet Engineering | 20 Nov 2026")
    assert not whole("Samir D'Souza, Fleet Engineering")
    assert whole("Confirm cover policy and secure the OEM slot")


def test_passage_taken_checks_the_value_when_the_quote_spans_several_passages():
    # the old path quotes one paragraph for a whole row: it lies inside no single passage, but a
    # cell value that is another row's passage (and none of its own) still shows the borrowing
    cards = _cards()
    rows = [[cards[0], cards[1]], [cards[2], cards[3]]]
    hit = _hit(f"{P1} {P2} {P3} {P4}")
    wide = engine._evidence_at(hit, f"{P1} {P2} {P3} {P4}")
    out = {
        f.field_id: engine._missing(f, "not_found_by_llm", DOCS).model_copy(
            update={"status": "populated", "value": v, "missing_reason": None, "evidence": [wide]}
        )
        for f, v in zip(cards, (P1, P3, P3, P4), strict=True)
    }
    _passage_taken([rows], {"risk_1": [P1, P2], "risk_2": [P3, P4]}, out)
    assert out["fix_1"].status == "missing"  # row 2's sentence in row 1's action slot
    assert out["fix_1"].missing_reason == "evidence_failed_verification"
    assert out["risk_1"].status == "populated"  # its own passage
    assert out["risk_2"].status == "populated"  # row 2 keeps its own sentence


def test_passage_taken_demotes_a_value_that_swallows_another_rows_passage():
    # the full-retrieval fallback may return a whole paragraph holding another row's sentences
    cards = _cards()
    rows = [[cards[0], cards[1]], [cards[2], cards[3]]]
    values = (f"{P3} {P4}", f"{P2} {P3}", P3, P4)  # all theirs / own and theirs / own / own
    out = {
        f.field_id: engine._missing(f, "not_found_by_llm", DOCS).model_copy(
            update={"status": "populated", "value": v, "missing_reason": None}
        )
        for f, v in zip(cards, values, strict=True)
    }
    _passage_taken([rows], {"risk_1": [P1, P2], "risk_2": [P3, P4]}, out)
    assert out["risk_1"].status == "missing"
    assert out["fix_1"].status == "populated"  # holds its own passage too: not decided here
    assert out["risk_2"].status == "populated" and out["fix_2"].status == "populated"


async def test_a_figure_cards_candidates_all_state_a_number():
    # a KPI card's row was given a definition sentence with no figure; its slot then took another
    # measure's amount from full retrieval. A figure card never needs a digitless passage
    cards = [
        _slot(
            f"{key}_{n}",
            f"[{token}]",
            unit="pptx:s3",
            label=token,
            card=f"1.{n}",
            context=context,
        )
        for n, name in ((1, "Total spend"), (2, "Cycle time"))
        for key, token, context in (("value", f"Value {n}", name), ("caption", name, None))
    ]
    hit = _hit(
        "The clock starts when the approver signs the request. Total spend was AED 12.4m for it. "
        "Average cycle time is 9 working days this year."
    )
    llm = FakeLLM(_assign(), *[_records_reply([], not_found=True)] * 6)
    await map_fields(CTX, cards, DOCS, FakeRetriever([hit]), llm)
    spec = json.loads(llm.calls[0][0][1]["content"])
    texts = [p["text"] for p in spec["passages"]]
    assert len(texts) == 2 and all(any(c.isdigit() for c in t) for t in texts)


def test_a_bullet_item_is_one_passage():
    # split by sentence, a bullet's second sentence competed as an item of its own and took the
    # row of the next bullet
    hit = _hit(
        "- Contract coverage has risen to 91%. The remaining gap is tail spend in two teams.\n"
        "• Two suppliers are below the delivery target. Recovery plans were issued.\n"
        "Plain prose is still split here. Each sentence is its own passage."
    )
    assert [p.text for p in _passages([hit])] == [
        "- Contract coverage has risen to 91%. The remaining gap is tail spend in two teams.",
        "• Two suppliers are below the delivery target. Recovery plans were issued.",
        "Plain prose is still split here.",
        "Each sentence is its own passage.",
    ]


def test_only_a_figure_slot_with_a_caption_makes_a_figure_card():
    def card(value_token, caption):
        return [
            _slot("a", f"[{value_token}]", label=value_token, context=caption),
            _slot("b", f"[{caption}]", label=caption),
        ]

    assert engine._figure_card(card("Value 1", "Total spend"))
    assert not engine._figure_card(card("Risk 1", "Owner"))  # a text card keeps every passage


def test_a_list_item_without_a_full_stop_and_a_numbered_line_are_split_as_before():
    hit = _hit(
        "- The supplier missed the delivery target. Next review of the plan is due in\n"
        "2026. The board approved the revised sourcing plan for the year."
    )
    assert [p.text for p in _passages([hit])] == [
        "- The supplier missed the delivery target.",
        "Next review of the plan is due in",
        "The board approved the revised sourcing plan for the year.",
    ]


def test_passage_taken_sees_one_sentence_of_another_rows_list_item():
    cards = _cards()
    rows = [[cards[0], cards[1]], [cards[2], cards[3]]]
    item = f"- {P3} {P4}"
    out = {
        f.field_id: engine._missing(f, "not_found_by_llm", DOCS).model_copy(
            update={"status": "populated", "value": v, "missing_reason": None}
        )
        for f, v in zip(cards, (f"{P1} {P3}", P2, f"{P3} {P4}", P4), strict=True)
    }
    _passage_taken([rows], {"risk_1": [P2], "risk_2": [item]}, out)
    assert out["risk_1"].status == "missing"  # holds a sentence of row 2's item
    assert out["risk_2"].status == "populated" and out["fix_2"].status == "populated"


def test_a_short_sentence_of_another_rows_item_demotes_nothing():
    # "Done." in a neighbour's bullet is no borrowed passage of a value that ends the same way
    cards = _cards()
    rows = [[cards[0], cards[1]], [cards[2], cards[3]]]
    own = f"{P1} The first phase is done."
    out = {
        f.field_id: engine._missing(f, "not_found_by_llm", DOCS).model_copy(
            update={"status": "populated", "value": v, "missing_reason": None}
        )
        for f, v in zip(cards, (own, P2, P3, P4), strict=True)
    }
    _passage_taken([rows], {"risk_1": [P2], "risk_2": [f"- {P3} Done."]}, out)
    assert out["risk_1"].status == "populated"
