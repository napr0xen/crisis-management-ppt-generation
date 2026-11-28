import uuid

import pytest

from doc_intel.core.config import get_settings
from doc_intel.ingestion.pipeline import NoText, ParseError, parse_and_chunk
from doc_intel.ingestion.quality import assess
from doc_intel.ingestion.schemas import ParsedDocument, ParsedElement, Quality

GOOD = "This is a perfectly ordinary paragraph of readable text. " * 3


def text(t=GOOD, page=None, **kw):
    return ParsedElement(element_type="text", text=t, page_number=page, **kw)


def table(rows, page=None, **kw):
    return ParsedElement(element_type="table", rows=rows, page_number=page, **kw)


def doc(*elements, pages=None, quality=None):
    return ParsedDocument(elements=list(elements), page_count=pages, quality=quality)


def test_clean_document_succeeds():
    q = assess(doc(text(page=1), pages=1), "pdf")
    assert (q.status, q.warnings) == ("success", [])


@pytest.mark.parametrize(
    "d",
    [
        doc(),
        doc(text("  \n ")),
        doc(table([[" ", ""], ["", "  "]])),
    ],
)
def test_no_text_fails(d):
    q = assess(d, "txt")
    assert (q.status, q.warnings) == ("failed", ["no_text"])


def test_table_cell_text_counts_as_text():
    assert assess(doc(table([["a", "b"], ["1", "2"]])), "xlsx").status != "failed"


def test_partial_conversion_is_carried_over():
    parsed = doc(text(), quality=Quality(status="needs_review", warnings=["partial_conversion"]))
    q = assess(parsed, "docx")
    assert (q.status, q.warnings) == ("needs_review", ["partial_conversion"])


def test_only_partial_conversion_is_carried_over():
    # a stale verdict from an earlier assess must not read as a partial conversion
    parsed = doc(text(), quality=Quality(status="needs_review", warnings=["ragged_table"]))
    assert assess(parsed, "docx") == Quality(status="success")


def test_empty_pages_for_pdf():
    q = assess(doc(text(page=1), text(page=3), pages=3), "pdf")
    assert q.warnings == ["empty_pages"] and q.status == "needs_review"


def test_row_pages_cover_later_pages():
    joined = table([["A", "B"], ["x" * 60, "1"], ["y" * 60, "2"]], page=1, row_pages=[2, 3])
    assert "empty_pages" not in assess(doc(joined, pages=3), "pdf").warnings


def test_page_and_density_checks_are_pdf_only():
    q = assess(doc(text("tiny", page=1), pages=5), "docx")
    assert q.warnings == [] and q.status == "success"


def test_low_text_for_pdf():
    q = assess(doc(text("short", page=1), text("bit", page=2), pages=2), "pdf")
    assert q.warnings == ["low_text"]


def test_ragged_table():
    q = assess(doc(table([["A", "B"], ["1"]])), "docx")
    assert q.warnings == ["ragged_table"]


@pytest.mark.parametrize("bad", ["�" * 5, "cafÃ© " * 3, "x\x00\x01\x02\x03"])
def test_garbled_text(bad):
    q = assess(doc(text(GOOD[:60] + bad)), "txt")
    assert q.warnings == ["garbled_text"]


def test_tabs_and_newlines_are_not_garbled():
    assert assess(doc(text("a\tb\nc\r" * 20)), "txt").warnings == []


def test_warning_order_is_fixed():
    parsed = doc(
        text("x�", page=1),
        table([["A", "B"], ["1"]], page=1),
        pages=2,
        quality=Quality(status="needs_review", warnings=["partial_conversion"]),
    )
    assert assess(parsed, "pdf").warnings == [
        "partial_conversion",
        "empty_pages",
        "low_text",
        "ragged_table",
        "garbled_text",
    ]


def test_old_parsed_json_without_quality_loads():
    old = ParsedDocument.model_validate_json('{"elements": [], "page_count": null}')
    assert old.quality is None


def test_zero_text_document_raises_no_text():
    with pytest.raises(NoText) as exc:
        parse_and_chunk(
            b"\n \n",
            "txt",
            document_id=uuid.uuid4(),
            filename="a.txt",
            max_tokens=100,
            tokenizer_model="unused",
        )
    assert (exc.value.code, exc.value.retry) == ("no_text", False)
    assert isinstance(exc.value, ParseError)


def test_parsed_document_carries_quality():
    parsed, chunks = parse_and_chunk(
        b"Hello there, this is a short note.\n",
        "txt",
        document_id=uuid.uuid4(),
        filename="a.txt",
        max_tokens=100,
        tokenizer_model="Qwen/Qwen3-Embedding-0.6B",
    )
    assert parsed.quality == Quality(status="success") and chunks


@pytest.fixture
def env(monkeypatch):
    def set_(**kv):
        for k, v in kv.items():
            monkeypatch.setenv(k, v)
        get_settings.cache_clear()

    yield set_
    monkeypatch.undo()
    get_settings.cache_clear()


def _pdf_warnings(chars):
    return assess(doc(text("a" * chars, page=1), pages=1), "pdf").warnings


@pytest.mark.parametrize(("chars", "warnings"), [(50, []), (49, ["low_text"])])
def test_low_text_boundary(chars, warnings):
    assert _pdf_warnings(chars) == warnings


def test_cover_page_passes():
    cover = "Crisis Response Annual Review 2026 Prepared for the Executive Board " * 6
    q = assess(doc(text(cover, page=1), pages=1), "pdf")
    assert (q.status, q.warnings) == ("success", [])


def test_numbers_only_table_page_passes():
    cells = ["1,234.56", "-12%", "$4.5m", "2026-03-04"]
    rows = [["Q1", "Q2", "Q3", "Q4"]] + [cells] * 10
    q = assess(doc(table(rows, page=1), pages=1), "pdf")
    assert (q.status, q.warnings) == ("success", [])


@pytest.mark.parametrize(("bad", "warnings"), [(10, []), (11, ["garbled_text"])])
def test_garbled_boundary(bad, warnings):
    parsed = doc(text("a" * (1000 - bad) + "�" * bad))
    assert assess(parsed, "txt").warnings == warnings


def test_scan_like_pdf_needs_review():
    q = assess(doc(text("Inv 12", page=1), text("Tot 9", page=3), pages=3), "pdf")
    assert (q.status, q.warnings) == ("needs_review", ["empty_pages", "low_text"])


def test_mojibake_is_garbled():
    q = assess(doc(text("CafÃ© itâ€™s " * 10 + "�" * 5)), "txt")
    assert q.warnings == ["garbled_text"]


def test_min_chars_env_override(env):
    env(PARSE_MIN_CHARS_PER_PAGE="10")
    assert _pdf_warnings(49) == []


def test_garbled_ratio_env_override(env):
    parsed = doc(text("a" * 980 + "�" * 20))
    assert assess(parsed, "txt").warnings == ["garbled_text"]
    env(PARSE_GARBLED_RATIO="0.05")
    assert assess(parsed, "txt").warnings == []
