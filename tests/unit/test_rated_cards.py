"""Phase 39: a keyed card set with a level slot per card (a risk register) is matched to the
source's rating sentence ("red/high for the inverter-card continuity exposure, amber/medium for
...") by one call naming each card's phrase; code reads the level from that phrase's clause."""

import json

from doc_intel.llm.prompts import load_prompt
from doc_intel.mapping.engine import map_fields
from tests.fakes import FakeLLM
from tests.unit.test_mapping_engine import CTX, DOCS, FakeRetriever, _hit
from tests.unit.test_row_groups import _records_reply, _slot

RATING = (
    "The forum heat map was red/high for the inverter-card continuity exposure, "
    "and amber/medium for imported copper pricing."
)
COVER = "We have 11 days of usable cover for inverter cards."
COPPER = "Copper input quotes are 8-12% above April levels."


def _cards():
    return [
        _slot(
            f"{k}_{n}",
            f"[{t} {n}]",
            unit="pptx:s8",
            label=f"{name} {t.lower()}",
            card=f"1.{n}",
            context=name,
        )
        for n, name in ((1, "Supply continuity"), (2, "Price inflation"))
        for k, t in (("level", "Level"), ("risk", "Risk description"))
    ]


def _ratings(*items):
    return json.dumps({"ratings": [{"n": n, "s": s, "phrase": p} for n, s, p in items]})


async def test_each_card_takes_the_level_its_phrase_is_rated_and_its_phrase_as_context():
    hit = _hit(f"{RATING} {COVER} {COPPER}")
    risk1 = _records_reply([(1, [COVER], [(hit, COVER)])])
    risk2 = _records_reply([(1, [COPPER], [(hit, COPPER)])])
    ratings = _ratings(
        (1, 1, "the inverter-card continuity exposure"), (2, 1, "imported copper pricing")
    )
    this = json.dumps({"checks": [{"about": "risk", "belongs": "this"}]})  # sibling heading check
    llm = FakeLLM(ratings, risk1, this, risk2, this)
    out = await map_fields(CTX, _cards(), DOCS, FakeRetriever([hit]), llm)
    assert (out["level_1"].status, out["level_1"].value) == ("populated", "High")
    assert (out["level_2"].status, out["level_2"].value) == ("populated", "Medium")
    assert [e.quote for e in out["level_1"].evidence] == [RATING]
    assert llm.calls[0][0][0]["content"] == load_prompt("rating_align")
    assert "inverter-card continuity exposure" in llm.calls[1][0][1]["content"]
    assert "Price inflation (imported copper pricing)" in llm.calls[1][0][1]["content"]
    assert out["risk_1"].value == COVER


async def test_a_phrase_not_in_its_sentence_or_given_twice_rates_nothing():
    hit = _hit(f"{RATING} {COVER} {COPPER}")
    none = _records_reply([], not_found=True)
    for reply in (
        _ratings((1, 1, "the inverter shortage"), (2, 1, "imported copper pricing")),
        _ratings((1, 1, "imported copper pricing"), (2, 1, "imported copper pricing")),
    ):
        out = await map_fields(
            CTX, _cards(), DOCS, FakeRetriever([hit]), FakeLLM(reply, *[none] * 8)
        )
        assert out["level_1"].status == "missing"


async def test_no_rating_sentence_means_no_rating_call():
    hit = _hit(f"{COVER} {COPPER}")
    none = _records_reply([], not_found=True)
    llm = FakeLLM(*[none] * 8)
    await map_fields(CTX, _cards(), DOCS, FakeRetriever([hit]), llm)
    assert all(c[0][0]["content"] != load_prompt("rating_align") for c in llm.calls)
