"""Grounded Q&A (system-design § 9.5): retrieve -> one JSON LLM call -> verify -> answer."""

import re
import uuid

from pydantic import BaseModel

from doc_intel.core.errors import UpstreamUnavailable
from doc_intel.core.tenancy import TenantContext
from doc_intel.embeddings.schemas import Hit
from doc_intel.llm.gateway import LLMClient, complete_json
from doc_intel.llm.prompts import load_prompt
from doc_intel.mapping.retriever import Retriever, format_hit, select_context
from doc_intel.mapping.schemas import LLMQuote
from doc_intel.mapping.verifier import verify_quote

NOT_FOUND = "I could not find this in the uploaded documents."
_MARKER = re.compile(r"\s?\[(\d+)\]")
_ROW_LABEL = re.compile(r"-R\d+\]")  # one per labelled table row
_TABLE_HEADER = re.compile(r"\A\s*\|.*\|\n\s*\|[ \-:|]+\|\n")  # header and separator lines


class _LLMCitation(BaseModel):
    marker: int
    chunk_id: str
    quote: str


class _LLMAnswer(BaseModel):
    answer_markdown: str
    citations: list[_LLMCitation]


class Citation(BaseModel):
    marker: int
    document_id: uuid.UUID
    chunk_id: uuid.UUID
    filename: str
    page_number: int | None
    section_heading: str | None
    quote: str


class Answer(BaseModel):
    answer_markdown: str
    citations: list[Citation]
    found: bool


def _verified(hits: list[Hit], chunk_id: str, quote: str) -> tuple[Hit, str] | None:
    """The hit and the quote it holds verbatim. The prompt labels table rows (`[T2-R03]`) and the
    model glues the header onto a later row: both are dropped to rescue a quote of ONE row, which
    must then be source text. More rows pin no claim to a line, and stay unverified."""
    if (hit := verify_quote(hits, chunk_id, quote)) is not None:
        return hit, quote
    labelled = LLMQuote(chunk_id=chunk_id, quote=quote).quote  # without the row labels
    row = _TABLE_HEADER.sub("", labelled).strip()
    one_row = "\n" not in row and len(_ROW_LABEL.findall(quote)) <= 1  # rows glued on one line
    if one_row and (hit := verify_quote(hits, chunk_id, row)) is not None:
        return hit, row
    return None


async def answer(
    ctx: TenantContext,
    question: str,
    document_ids: list[uuid.UUID] | None,
    retriever: Retriever,
    llm: LLMClient,
) -> Answer:
    not_found = Answer(answer_markdown=NOT_FOUND, citations=[], found=False)
    try:
        hits = await retriever.search(ctx, question, document_ids)
    except Exception as exc:  # Ollama embedder or Qdrant down
        raise UpstreamUnavailable() from exc
    if not hits:
        return not_found
    hits = select_context(hits)
    sources = "\n\n".join(format_hit(h) for h in hits)
    messages = [
        {"role": "system", "content": load_prompt("qa")},
        {"role": "user", "content": f"Chunks:\n\n{sources}\n\nQuestion: {question}"},
    ]
    reply = await complete_json(llm, messages, _LLMAnswer)
    citations = []
    for c in reply.citations:
        if found := _verified(hits, c.chunk_id, c.quote):  # metadata from the hit, never the LLM
            hit, quote = found
            citations.append(
                Citation(
                    marker=c.marker,
                    document_id=hit.document_id,
                    chunk_id=hit.chunk_id,
                    filename=hit.filename,
                    page_number=hit.page_number,
                    section_heading=hit.section_heading,
                    quote=quote,
                )
            )
    if not citations:
        return not_found
    kept = {c.marker for c in citations}
    # shortcut: a sentence whose only marker failed verification stays in the answer uncited,
    # drop such sentences if the eval shows unsupported claims surviving.
    text = _MARKER.sub(lambda m: m[0] if int(m[1]) in kept else "", reply.answer_markdown)
    return Answer(answer_markdown=text, citations=citations, found=True)
