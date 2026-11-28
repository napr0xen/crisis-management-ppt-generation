"""Parse-quality checks: cheap, deterministic signals that a parse lost or mangled content."""

import re

from doc_intel.core.config import get_settings
from doc_intel.ingestion.schemas import ParsedDocument, Quality

# shortcut: defaults tuned on two PDFs plus boundary cases, re-tune PARSE_MIN_CHARS_PER_PAGE /
# PARSE_GARBLED_RATIO when a valid PDF is flagged
# U+FFFD, C0/C1 controls except \t \n \r, UTF-8 read as Latin-1/CP1252
_GARBLE = re.compile("�|[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]|Ã[\x80-\xbf]|â€")


def assess(doc: ParsedDocument, ext: str) -> Quality:
    s = get_settings()
    texts = [e.text for e in doc.elements]
    texts += [cell for e in doc.elements for row in e.rows or [] for cell in row]
    total = sum(len(t) for t in texts)
    if not any(t.strip() for t in texts):
        return Quality(status="failed", warnings=["no_text"])
    prior = doc.quality.warnings if doc.quality else []
    warnings = [w for w in prior if w == "partial_conversion"]  # the parser's own signal
    if ext == "pdf" and doc.page_count:
        covered = {e.page_number for e in doc.elements}.union(
            p for e in doc.elements for p in e.row_pages or []
        )
        if any(p not in covered for p in range(1, doc.page_count + 1)):
            warnings.append("empty_pages")
        if total / doc.page_count < s.parse_min_chars_per_page:
            warnings.append("low_text")
    if any(
        e.rows and any(len(row) != len(e.rows[0]) for row in e.rows)
        for e in doc.elements
        if e.element_type == "table"
    ):
        warnings.append("ragged_table")
    if sum(len(_GARBLE.findall(t)) for t in texts) / total > s.parse_garbled_ratio:
        warnings.append("garbled_text")
    return Quality(status="needs_review" if warnings else "success", warnings=warnings)
