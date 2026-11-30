from doc_intel.ingestion.docling_parser import _clean


def test_clean_keeps_line_breaks_and_collapses_spaces():
    assert _clean("Region   Total\n\n  North  4.2m \n") == "Region Total\nNorth 4.2m"
