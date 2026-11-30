"""Phase 39: a keyed template table (KPI rows x Target/Actual/Status) is aligned to one source
table by one call (row ids and headers); code reads and verifies the cells."""

import json
import uuid

from doc_intel.embeddings.schemas import Hit
from doc_intel.ingestion.schemas import TableRow
from doc_intel.llm.prompts import load_prompt
from doc_intel.mapping.engine import map_fields
from tests.fakes import FakeLLM
from tests.unit.test_mapping_engine import CTX, DOCS
from tests.unit.test_row_groups import _kpi_rows, _records_reply

HEAD = ("Measure", "Threshold", "Final")
ROWS = [
    ("Benefits accepted in the register", "AED 3.50m minimum", "AED 3.84m"),
    ("Invoice value without a valid PO", "5.0% maximum", "6.8%"),
]


def _table_hit():
    lines = ["| " + " | ".join(HEAD) + " |", "| --- | --- | --- |"]
    lines += ["| " + " | ".join(r) + " |" for r in ROWS]
    return Hit(
        chunk_id=uuid.uuid4(),
        document_id=DOCS[0],
        filename="k.docx",
        page_number=None,
        section_heading=None,
        element_type="table",
        text="\n".join(lines),
        score=0.5,
        chunk_index=3,
        rows=[
            TableRow(id=f"T1-R{n:02d}", cells=dict(zip(HEAD, r, strict=True)))
            for n, r in enumerate(ROWS, 1)
        ],
    )


class Retr:
    def __init__(self, tables, hits=()):
        self.tables, self.hits = tables, list(hits)

    async def table_chunks(self, ctx, document_ids):
        return self.tables

    async def search(self, ctx, query, document_ids, k=20, top_n=8, heading=None):
        return self.hits

    async def opening(self, ctx, document_ids, n=2):
        return []


def _align(rows, columns):
    return json.dumps(
        {
            "rows": [{"n": n, "row_id": r} for n, r in rows],
            "columns": [{"n": n, "header": h} for n, h in columns],
        }
    )


COLUMNS = [(1, "Threshold"), (2, "Final"), (3, None)]


async def test_aligned_rows_are_read_from_their_source_row_and_verified():
    fields = _kpi_rows(["Cost savings", "Off-PO spend"])
    llm = FakeLLM(_align([(1, "T1-R01"), (2, "T1-R02")], COLUMNS))
    out = await map_fields(CTX, fields, DOCS, Retr([_table_hit()]), llm)
    got = {k: (out[k].status, out[k].value) for k in ("t1", "a1", "t2", "a2")}
    assert got == {
        "t1": ("populated", 3.5),
        "a1": ("populated", 3.84),
        "t2": ("populated", 5),
        "a2": ("populated", 6.8),
    }
    assert [e.row_id for e in out["t2"].evidence] == ["T1-R02"]
    assert out["s1"].status == "missing"  # no source column: a status rule may compute it
    assert len(llm.calls) == 1 and llm.calls[0][0][0]["content"] == load_prompt("table_align")
    spec = json.loads(llm.calls[0][0][1]["content"])
    labels = [r["label"] for r in spec["template"]["rows"]]
    assert labels == ["KPIs / Cost savings", "KPIs / Off-PO spend"]


async def test_one_source_row_given_to_two_template_rows_aligns_neither():
    fields = _kpi_rows(["Cost savings", "Off-PO spend"])
    none = _records_reply([], not_found=True)
    llm = FakeLLM(_align([(1, "T1-R01"), (2, "T1-R01")], COLUMNS), *[none] * 6)
    out = await map_fields(CTX, fields, DOCS, Retr([_table_hit()], [_table_hit()]), llm)
    assert out["t1"].status == out["t2"].status == "missing"


async def test_an_unknown_row_id_or_header_is_never_read():
    fields = _kpi_rows(["Cost savings", "Off-PO spend"])
    none = _records_reply([], not_found=True)
    reply = _align([(1, "T1-R01"), (2, "T9-R07")], [(1, "Threshold"), (2, "Result"), (3, None)])
    llm = FakeLLM(reply, *[none] * 6)
    out = await map_fields(CTX, fields, DOCS, Retr([_table_hit()], [_table_hit()]), llm)
    assert {out[k].status for k in ("t1", "a1", "t2", "a2")} == {"missing"}


async def test_no_source_table_means_no_alignment_call():
    fields = _kpi_rows(["Cost savings", "Off-PO spend"])
    none = _records_reply([], not_found=True)
    llm = FakeLLM(*[none] * 6)
    await map_fields(CTX, fields, DOCS, Retr([]), llm)
    assert all(c[0][0]["content"] != load_prompt("table_align") for c in llm.calls)


async def test_one_header_given_to_two_template_columns_is_never_read():
    fields = _kpi_rows(["Cost savings", "Off-PO spend"])
    none = _records_reply([], not_found=True)
    reply = _align([(1, "T1-R01"), (2, "T1-R02")], [(1, "Final"), (2, "Final"), (3, None)])
    llm = FakeLLM(reply, *[none] * 6)
    out = await map_fields(CTX, fields, DOCS, Retr([_table_hit()], [_table_hit()]), llm)
    assert {out[k].status for k in ("t1", "a1", "t2", "a2")} == {"missing"}
