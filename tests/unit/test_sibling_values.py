"""Two entity slots of one unit never share a value when one label names the issuing institution
(`sibling_value`); the slot prompts say an account or product label wants its own name."""

import pytest

from doc_intel.llm.prompts import load_prompt
from doc_intel.mapping.engine import _sibling_values, resolve
from tests.unit.test_mapping_engine import DOCS, _cand, _ext, _field, _hit


def _slot(fid, label, slide="1"):
    return _field("text", fid).model_copy(
        update={"label": label, "anchor_id": f"pptx:s{slide}:sh1:p0"}
    )


def _res(fid, value, status="populated"):
    quote = f"Name: {value}"
    hit = _hit(quote)
    r = resolve(_slot(fid, "L"), [hit], _ext(_cand(value, (hit, quote))), DOCS)
    return r if status == "populated" else r.model_copy(update={"status": status})


@pytest.mark.parametrize(
    ("acct", "bank"),
    [
        ("Account name", "Bank / institution"),
        ("Nombre de la cuenta", "Banco emisor"),
    ],
)
def test_the_slot_not_naming_an_institution_loses_the_shared_value(acct, bank):
    fields = [_slot("a", acct), _slot("b", bank)]
    results = {"a": _res("a", "Caja Norte"), "b": _res("b", "caja  norte", "partial")}
    _sibling_values(fields, results)
    assert (results["a"].status, results["a"].missing_reason) == (
        "missing",
        "evidence_failed_verification",
    )
    assert results["a"].value is None and results["b"].status == "partial"


@pytest.mark.parametrize(
    "labels",
    [
        ("Account name", "Holder name"),
        ("Issuing bank", "Lender institution"),
        ("Plan name", "Service provider"),
    ],
)
def test_neither_or_both_naming_an_institution_changes_nothing(labels):
    fields = [_slot("a", labels[0]), _slot("b", labels[1])]
    results = {"a": _res("a", "Caja Norte"), "b": _res("b", "Caja Norte")}
    _sibling_values(fields, results)
    assert {r.status for r in results.values()} == {"populated"}


def test_different_values_or_different_slides_change_nothing():
    fields = [_slot("a", "Account name"), _slot("b", "Bank name"), _slot("c", "Bank", "2")]
    results = {
        "a": _res("a", "Business Current"),
        "b": _res("b", "Caja Norte"),
        "c": _res("c", "Business Current"),
    }
    _sibling_values(fields, results)
    assert {r.status for r in results.values()} == {"populated"}


@pytest.mark.parametrize("name", ["field_extract", "slot_values"])
def test_the_prompts_tell_an_account_label_from_the_issuing_institution(name):
    assert "never the name of the institution issuing the document" in load_prompt(name)
