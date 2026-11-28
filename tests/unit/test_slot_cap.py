"""Phase 35: slot_cap and the batching of records groups and loose slots by window."""

import json
import math

import pytest

from doc_intel.core.config import get_settings
from doc_intel.mapping.engine import _own_rows, map_fields, slot_cap
from doc_intel.mapping.extractor import _records_spec
from doc_intel.mapping.retriever import format_hit
from doc_intel.mapping.schemas import LLMCell, LLMRow
from tests.fakes import FakeLLM
from tests.unit.test_batch_mapping import _slot as _loose
from tests.unit.test_batch_mapping import _slots_spec
from tests.unit.test_mapping_engine import CTX, DOCS, FakeRetriever, _hit
from tests.unit.test_row_groups import _records_reply, _slot, _slot_grid

STEMS = [("Name", "text"), ("City", "text"), ("Team", "text"), ("Role", "text")]


@pytest.fixture
def window(monkeypatch):
    def set_window(num_ctx: int) -> None:
        monkeypatch.setenv("LLM_NUM_CTX", str(num_ctx))
        get_settings.cache_clear()

    yield set_window
    monkeypatch.undo()
    get_settings.cache_clear()


def _lines(rows):
    return [" ".join(f"{stem}{r}" for stem, _ in STEMS) for r in range(1, rows + 1)]


def _grid_reply(hit, lines, ns):
    recs = [(n, [f"{s}{n}" for s, _ in STEMS], [(hit, lines[n - 1])]) for n in ns]
    return _records_reply(recs)


def _spec_ns(llm, call):
    user = llm.calls[call][0][1]["content"]
    spec = json.loads(user.removeprefix("Records:\n").split("\n\nChunks:")[0])
    return [r["n"] for r in spec["records"]], sum(len(r["slots"]) for r in spec["records"])


@pytest.mark.parametrize("ctx, cap", [(8192, 7), (16384, 22), (32768, 45)])
def test_slot_cap_follows_the_window(window, ctx, cap):
    window(ctx)
    assert slot_cap() == cap


def test_records_spec_numbers_from_start():
    group = [[_slot("a", "[A 1]")], [_slot("b", "[A 2]")]]
    assert [r["n"] for r in _records_spec(group, (), 9)["records"]] == [9, 10]


@pytest.mark.parametrize("ctx", [8192, 16384])
async def test_a_big_grid_is_split_into_even_batches_with_global_n(window, ctx):
    window(ctx)
    fields = _slot_grid(STEMS, 8)
    lines = _lines(8)
    hit = _hit("\n".join(lines))
    k = math.ceil(8 / max(1, slot_cap() // 4))
    size = math.ceil(8 / k)
    replies = [
        _grid_reply(hit, lines, range(i * size + 1, min(8, (i + 1) * size) + 1)) for i in range(k)
    ]
    llm = FakeLLM(*replies)
    results = await map_fields(CTX, fields, DOCS, FakeRetriever([hit]), llm)
    assert len(llm.calls) == k > 1
    seen = []
    for i in range(k):
        ns, slots = _spec_ns(llm, i)
        assert ns == list(range(i * size + 1, min(8, (i + 1) * size) + 1))
        assert slots <= max(slot_cap(), 4)
        seen += ns
    assert seen == list(range(1, 9))
    assert list(results) == [f.field_id for f in fields]
    for r in range(1, 9):
        for c, (stem, _) in enumerate(STEMS):
            res = results[f"g{r}_{c}"]
            assert res.status == "populated" and res.value == f"{stem}{r}"
            assert [e.quote for e in res.evidence] == [lines[r - 1]]


async def test_a_record_outside_its_batch_is_dropped(window):
    window(16384)  # two batches of rows 1-4 and 5-8
    fields = _slot_grid(STEMS, 8)
    lines = _lines(8)
    hit = _hit("\n".join(lines))
    stray = _records_reply([(1, ["X1", "X2", "X3", "X4"], [(hit, lines[0])])])
    second = json.loads(_grid_reply(hit, lines, range(5, 9)))
    second["records"] += json.loads(stray)["records"]
    llm = FakeLLM(_grid_reply(hit, lines, range(1, 5)), json.dumps(second))
    results = await map_fields(CTX, fields, DOCS, FakeRetriever([hit]), llm)
    assert results["g1_0"].value == "Name1" and results["g1_0"].status == "populated"
    assert results["g5_0"].value == "Name5"


async def test_a_group_under_the_cap_is_one_call_from_one(window):
    window(32768)
    fields = _slot_grid(STEMS, 8)
    lines = _lines(8)
    hit = _hit("\n".join(lines))
    llm = FakeLLM(_grid_reply(hit, lines, range(1, 9)))
    await map_fields(CTX, fields, DOCS, FakeRetriever([hit]), llm)
    assert len(llm.calls) == 1 and _spec_ns(llm, 0) == (list(range(1, 9)), 32)


async def test_a_small_group_stays_one_call_at_8k(window):
    window(8192)
    fields = _slot_grid(STEMS[:2], 3)  # 6 slots <= 7
    lines = _lines(3)
    hit = _hit("\n".join(lines))
    recs = [(n, [f"Name{n}", f"City{n}"], [(hit, lines[n - 1])]) for n in (1, 2, 3)]
    llm = FakeLLM(_records_reply(recs))
    await map_fields(CTX, fields, DOCS, FakeRetriever([hit]), llm)
    assert len(llm.calls) == 1 and _spec_ns(llm, 0)[0] == [1, 2, 3]


@pytest.mark.parametrize("ctx, size", [(8192, 7), (32768, 12)])
async def test_loose_batches_hold_min_of_twelve_and_the_cap(window, ctx, size):
    window(ctx)
    first = [_loose(1, slide=1)]
    rest = [_loose(i, f"Label {i}") for i in range(2, 22)]  # 20 slots on slide 2
    chunks = [rest[i : i + size] for i in range(0, 20, size)]
    llm = FakeLLM(*(['{"slots": []}'] * (1 + len(chunks))))  # the opening unit is a batch too
    await map_fields(CTX, [*first, *rest], DOCS, FakeRetriever([_hit("Lead: Acme")]), llm)
    sizes = [len(_slots_spec(llm, i)["slots"]) for i in range(1, 1 + len(chunks))]
    assert sizes == [len(c) for c in chunks]


def _rows(n):
    return [LLMRow(value=[LLMCell(slot="a", value=f"v{i}")], quotes=[]) for i in range(1, n + 1)]


def _verdicts(*belongs):
    return json.dumps({"checks": [{"about": "r", "belongs": b} for b in belongs]})


def _sent(llm, call):
    user = json.loads(llm.calls[call][0][1]["content"])
    return [r["values"][0] for r in user["rows"]]


async def test_the_row_check_is_sliced_evenly_by_the_cap(window):
    window(8192)  # cap 7: ceil(16/7) = 3 slices of ceil(16/3) = 6, 6, 4
    rows = _rows(16)
    k = math.ceil(16 / slot_cap())
    size = math.ceil(16 / k)
    sizes = [min(size, 16 - i * size) for i in range(k)]
    llm = FakeLLM(
        _verdicts(*["this"] * sizes[0]),
        _verdicts("this", "other", *["this"] * (sizes[1] - 2)),
        _verdicts(*["unknown"] * sizes[2]),
    )
    kept = await _own_rows(llm, "Heading", [], [], rows)
    assert len(llm.calls) == k == 3
    assert all(len(_sent(llm, i)) <= slot_cap() for i in range(k))
    dropped = rows[size + 1]
    assert [r for r in rows if r is not dropped] == kept


async def test_an_invalid_slice_keeps_its_rows_and_the_others_still_drop(window):
    window(8192)
    rows = _rows(12)  # two slices of 6
    llm = FakeLLM("not json", "not json", _verdicts("other", *["this"] * 5))
    kept = await _own_rows(llm, "Heading", [], [], rows)
    assert kept == rows[:6] + rows[7:]


async def test_a_big_window_checks_all_rows_in_one_call(window):
    window(32768)
    llm = FakeLLM(_verdicts(*["this"] * 16))
    assert await _own_rows(llm, "Heading", [], [], _rows(16)) == _rows(16)
    assert len(llm.calls) == 1


async def test_a_later_batch_names_its_record_range_and_the_first_does_not(window):
    window(16384)  # two batches of rows 1-4 and 5-8
    fields = _slot_grid(STEMS, 8)
    lines = _lines(8)
    hit = _hit("\n".join(lines))
    llm = FakeLLM(_grid_reply(hit, lines, range(1, 5)), _grid_reply(hit, lines, range(5, 9)))
    await map_fields(CTX, fields, DOCS, FakeRetriever([hit]), llm)
    first, second = (llm.calls[i][0][1]["content"] for i in (0, 1))
    assert "Only records" not in first
    assert "Only records n=5 to 8 are asked here" in second
    assert "skip the first 4" in second


async def test_an_unbatched_group_message_is_unchanged(window):
    window(32768)
    fields = _slot_grid(STEMS, 8)
    lines = _lines(8)
    hit = _hit("\n".join(lines))
    llm = FakeLLM(_grid_reply(hit, lines, range(1, 9)))
    await map_fields(CTX, fields, DOCS, FakeRetriever([hit]), llm)
    system, user = (m["content"] for m in llm.calls[0][0][:2])
    assert user.startswith("Records:\n") and "Only records" not in user
    assert user.endswith(format_hit(hit)) and "Only records" not in system
