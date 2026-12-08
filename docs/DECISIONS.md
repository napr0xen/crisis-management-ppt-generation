# Architecture Decision Records

Status values: `Accepted`, `Superseded by ADR-NNN`. Add new ADRs at the bottom. Never rewrite an accepted ADR: supersede it.

Names used below (tables, endpoints, paths) are defined in [data-model.md](data-model.md) and [api-specification.md](api-specification.md).

---

## ADR-001 — Hybrid execution topology on Apple Silicon

**Status:** Accepted

**Context.** Target machine: MacBook Pro M5 Pro, 24 GB unified memory, macOS. ML workloads (Ollama, BGE-M3, reranker, Docling) need Metal/MPS. Docker on macOS runs a Linux VM with no GPU access.

**Decision.**
- Docker Compose runs the stateful, non-ML services: **Open WebUI**, **PostgreSQL 16**, **Qdrant**.
- Native macOS runs everything that needs acceleration: the **FastAPI backend** (`uv`, Python 3.12) with Docling + RapidOCR, BGE-M3, and the optional BGE reranker in-process, plus **Ollama** (Metal).
- Containers reach native services through `host.docker.internal`. Host ports for Postgres and Qdrant bind to `127.0.0.1` only.

**Trade-offs.** Two runtimes to manage (Compose + `uv run`). In return, ML runs 5–10× faster than CPU-in-VM, and the Docker VM can stay small (≤ 3 GB).

---

## ADR-002 — Open WebUI as the UI via a thin Pipe Function

**Status:** Accepted

**Context.** We need a chat UI with auth, chat history, and file upload, without building one. Open WebUI's built-in RAG would compete with ours and cannot enforce our citation rules.

**Decision.**
- Use one **Open WebUI Pipe Function** (`integrations/openwebui/doc_intel_pipe.py`) as the only bridge. Its job:
  1. Ignore internal task calls: return early if `__metadata__["task"]` is set or the last user message starts with `### Task:` (title/tag/follow-up generation).
  2. Upload any new chat files to `POST /v1/pipe/files`.
  3. Forward `user_id`, `chat_id`, `messages`, and file references to `POST /v1/pipe/chat`.
  4. Relay backend SSE `status` events to `__event_emitter__` and yield `delta` text.
- Turn off Open WebUI's built-in RAG for these files by setting the Pipe model's capabilities `file_context: false` and `builtin_tools: false`. `BYPASS_EMBEDDING_AND_RETRIEVAL=true` only skips embedding: Open WebUI still injects the full file text when file context is on. Verified against Open WebUI v0.13.4 in Phase 2; details and the file-reading API are in [architecture.md § 5](architecture.md#5-open-webui-pipe-design).
- The Pipe holds no business logic.

**Trade-offs.** The Pipe depends on Open WebUI's function API (`__user__`, `__metadata__`, `__files__`, `__event_emitter__`), which can change between versions. Mitigation: pin the Open WebUI image tag and keep the Pipe under 200 lines.

---

## ADR-003 — Docling + RapidOCR with native fallbacks; structural chunking

**Status:** Accepted

**Decision.**
- **PDF, DOCX, PPTX** are parsed by Docling (layout model, TableFormer, RapidOCR for scanned pages).
- **XLSX** uses `openpyxl` (read-only, `data_only=True`), **CSV** uses the stdlib `csv` module, and **TXT/MD** are read as plain text (MD split on headings). These formats don't need a layout model, and the fallbacks are fast and use little RAM.
- Chunking follows document structure (section → paragraphs; tables are separate chunks) and never uses fixed windows across sections. Every chunk carries `document_id`, `filename`, `page_number`, `section_heading`, `element_type` (`text` | `table`), `chunk_index`.
- The parsed document is stored at `parsed/{document_id}.json`, so re-chunking or re-embedding doesn't need a re-parse.

**Trade-offs.** Docling's models add about 1.5–2 GB of peak RAM during ingestion, so ingestion runs one document at a time (ADR-010).

---

## ADR-004 — BGE-M3 dense + sparse in Qdrant with RRF; optional lazy reranker

**Status:** Superseded by ADR-011

**Decision.**
- `BAAI/bge-m3` (via `FlagEmbedding`, fp16 on MPS) produces a 1024-dim dense vector and learned sparse lexical weights for each chunk in one pass. Verified in Phase 3 with FlagEmbedding 1.4.2 on transformers 5.23 / torch 2.15. Models are fetched with `huggingface_hub.snapshot_download` skipping the unused ONNX export (~2.3 GB), and work offline from the HF cache afterwards.
- Qdrant collection `doc_chunks` has named vectors `dense` (cosine) and `sparse`. Hybrid search runs two prefetches (dense and sparse), each tenant-filtered, fused with **Reciprocal Rank Fusion**.
- `BAAI/bge-reranker-v2-m3` is **off by default** (`RERANKER_ENABLED=false`). When enabled it is lazy-loaded on first use and reranks the fused top-k.
- Qdrant is accessed **only** through `src/doc_intel/vector/qdrant_store.py`, whose methods require a `TenantContext`.

**Trade-offs.** One model gives both retrieval modes, so we don't need a separate BM25 index. The reranker improves precision but costs about 1.5 GB of RAM and latency, so it's opt-in.

---

## ADR-005 — Provider-agnostic LLM gateway, default local Ollama

**Status:** Accepted

**Decision.**
- `src/doc_intel/llm/gateway.py` defines an `LLMClient` protocol with one method: `complete(messages, json_schema | None) -> str`. A `stream()` method is added only when a phase needs token streaming (Q&A isn't token-streamed: answers are verified first).
- Implementations, chosen by `LLM_PROVIDER` in `.env`:
  - `ollama` (default) → `OllamaClient` on Ollama's **native** `POST /api/chat` with `think`, `format` (the JSON schema), `options.num_ctx` and `options.num_predict = min(num_ctx // 2, 4096)`, or 8192 from a 32k window (`WIDE_REPLY_TOKENS`, Phase 32: a 40-anchor IR batch at ~130 tokens a field, an empty 5x6 table filled cell by cell, ran past 4096 and was cut off) (with `think` on: `max(that, num_ctx - prompt_tokens(num_ctx))`, `prompt_tokens(n) = max(6144, n // 2)`, because reasoning tokens count against the same cap and a long reasoning would cut the JSON off; the field-extraction chunk budget is sized from `prompt_tokens`, the IR builder and Q&A stay sized for an 8k window). Without that cap, a schema-constrained reply that degenerates (e.g. endless whitespace) runs until `LLM_TIMEOUT_SECONDS`. A reply that is still invalid after the one JSON retry raises `LLMInvalidOutput` with `retry = False`: at temperature 0, re-running the job fails the same way. Not Ollama's OpenAI-compatible `/v1`: measured in Phase 4, `/v1` ignores `num_ctx` and runs at 4096 tokens, which would silently cut the start (the instructions) of a Q&A prompt.
  - `openai_compat` (named `openai` before Phase 17) → `OpenAICompatClient` on `{LLM_BASE_URL}/chat/completions` with `temperature: 0`, `max_tokens` (the same cap as Ollama's `num_predict`; `mlx_lm.server` defaults to only 512), `chat_template_kwargs: {"enable_thinking": LLM_ENABLE_THINKING}` only when `LLM_CHAT_TEMPLATE_KWARGS=true` (switches Qwen3 reasoning off on `mlx_lm.server`, LM Studio and vLLM; off by default because strict OpenAI-compatible servers reject unknown fields with 400), `response_format: json_schema` and a bearer `LLM_API_KEY`. Servers that ignore `response_format` (`mlx_lm.server` does, and Qwen3 then fences its JSON in markdown or wraps it in prose) are covered three ways: the JSON schema is also appended to the last user turn (`with_schema`), the first JSON object is cut out of the reply (`extract_json`: leading `<think>` block, markdown fences, prose; never an object nested in an earlier one that did not parse, so a cut-off or broken reply fails as `json_invalid` and the retry is told so: Phase 32, a broken reply was read as its first field and the retry was told `fields: missing`), and the Pydantic validation's one retry names each failing field (cause: Phase 18 live test, `extract_template` failed `LLMInvalidOutput` twice on `mlx_lm.server`). Meant for local servers such as Apple's `mlx_lm.server` (Phase 17: faster than Ollama on Apple silicon); embeddings stay on Ollama (`EMBEDDING_BASE_URL`). `LLM_NUM_CTX` is not sent: it must match the server's context, because prompts are sized from it.
  - `anthropic` is planned (FR-17), not built; an unknown provider fails at startup.
- Default model: `qwen3:14b` (Q4_K_M, measured 10.0 GB resident at `num_ctx = 8192`). Low-RAM fallback: `qwen3:4b` (measured 3.9 GB at `num_ctx = 8192`).
- Thinking is off by default (`LLM_ENABLE_THINKING=false` sends `think: false`, or `enable_thinking: false` on `openai_compat` when `LLM_CHAT_TEMPLATE_KWARGS=true`). A leading `<think>…</think>` block is still removed before JSON parsing or citation checks; a `</think>` quoted from a document further on is kept.
- Structured outputs (Q&A, Template IR, field extraction, intent routing) always use JSON-schema-constrained output and are validated with Pydantic (`complete_json`). Invalid output gets 1 retry with a corrective message that lists each Pydantic error as field path and message (at most 10, never the input values, which can be document text), then the step fails (`LLMError` → `503 upstream_unavailable`). The retry carries the original messages plus the failed reply cut to 1,500 characters, so attempts never stack. In mapping, invalid output twice makes that field `missing(llm_error)` (system-design § 7); an unreachable LLM still fails the step.
- Temperature is 0 for every call.

**Trade-offs.** No LangChain/LlamaIndex: the adapter is roughly 150 lines and we control every prompt. Cloud providers send document text off-machine, so they need explicit opt-in through `.env` (see requirements NFR-1).

---

## ADR-006 — Four-stage template engine; PPTX/DOCX/XLSX in-place, PDF source-only

**Status:** Accepted

**Decision.**
1. **Anchor Map (deterministic).** `python-pptx`, `python-docx` + `lxml`, and `openpyxl` enumerate every writable location with a stable positional `anchor_id`.
2. **Template IR (LLM-assisted).** The LLM turns the Anchor Map into `TemplateIR` fields. A validator rejects unknown or duplicate `anchor_id`s and any field without a `write_mode` that is valid for its anchor kind.
3. **Field mapping (evidence-grounded RAG).** Each field is retrieved and extracted separately, producing a `FieldMappingResult`. Quotes are verified deterministically (ADR-007).
4. **Surgical write.** The template file is cloned and only the XML of anchors present in the IR is mutated. PPTX/DOCX go through python-pptx/python-docx + lxml. **XLSX is patched at the zip/XML level** (worksheet `<c>` elements, inline strings, `fullCalcOnLoad`), because `openpyxl` drops charts and images when it re-saves.
- Missing and conflict fields are written as configurable markers (`MISSING_MARKER`, `CONFLICT_MARKER`).
- Non-fillable PDFs can be **sources only**. They are never accepted as templates.

**Trade-offs.** Positional anchors are stable only for the exact template file, which is fine because template uploads are immutable. v1 never adds slides, shapes, or table rows (`shortcut:` documented in system-design.md).

---

## ADR-007 — Zero fabrication: deterministic citation verification, no auto-resolution

**Status:** Accepted

**Decision.**
- The LLM must return verbatim `quote`s tied to `chunk_id`s it was shown.
- The verifier (`src/doc_intel/mapping/verifier.py`, shared with Q&A) accepts a quote only if:
  - its `chunk_id` was in that field's tenant-scoped retrieval set, and
  - the normalized quote is a substring of the normalized chunk text.
- Typed values (number, currency, date, percent) must also appear in a verified quote.
- `status = populated` requires at least 1 verified evidence item (or `provenance = user`). Everything else becomes `missing`, `partial`, or `conflict`.
- Text, list and table values are `populated` only when every item appears in a verified quote; otherwise `partial`.
- Two or more verified candidates with different normalized values give `conflict`. The system **never** picks one; only a user edit resolves it.

**Trade-offs.** Some fields that a human would accept as paraphrases end up `missing`. That is the intended bias: a false `missing` is recoverable, a fabricated value is not.

---

## ADR-008 — Persistence boundaries; project = chat; versioned JSONB results

**Status:** Accepted

**Decision.**

| Store | Owns |
|---|---|
| Open WebUI DB (container volume) | users, auth sessions, chats, messages |
| App PostgreSQL 16 | `projects`, `documents`, `jobs`, `templates`, `template_irs`, `mapping_runs`, `artifacts` |
| Qdrant | `doc_chunks` vectors + tenant payload |
| `StorageBackend` (`./data/storage/`) | immutable uploads, parsed JSON, versioned output artifacts |

- A project is created on demand per `openwebui_chat_id`. Direct API clients can also create projects without a chat.
- `TemplateIR` versions (`template_irs.ir`) and mapping results (`mapping_runs.results`) are JSONB. Each conversational edit creates a new `mapping_runs` row (`parent_run_id`) rather than mutating the old one.
- The backend never reads the Open WebUI DB.

**Trade-offs.** JSONB results can't be queried per field efficiently. That's acceptable at our scale (≤ a few hundred fields per run).

---

## ADR-009 — Tenant isolation and authentication

**Status:** Accepted

**Decision.**
- The FastAPI backend binds `127.0.0.1:8000`.
- Every `/v1` call except `/v1/health` and the signed download requires `Authorization: Bearer <PIPE_SHARED_SECRET>` (constant-time compare) and `X-OWUI-User-Id`. `/v1/pipe/*` also requires `X-OWUI-Chat-Id`.
- The identity headers are trusted **only** because the shared secret matched.
- Every table row and every Qdrant point carries `user_id` + `project_id`. Every query and search filters on both.
- Child tables reference `projects(id, user_id)` with a composite FK, so a row can't point at another user's project.
- A resource owned by someone else returns **404**, never 403.
- Artifact downloads use HMAC-SHA256 signed URLs over `artifact_id|user_id|exp` with `SIGNED_URL_TTL_S=900`.

**Trade-offs.** Single shared secret: anyone with the secret and local access can claim any user id. Acceptable for a single-machine deployment. `shortcut: shared-secret + identity headers, upgrade to per-user signed tokens (JWT from Open WebUI) before any multi-host or network-exposed deployment.`

---

## ADR-010 — Postgres-backed job queue with in-process worker

**Status:** Accepted

**Decision.**
- Long work (`ingest_document`, `extract_template`, `run_mapping`, `render_artifact`) goes into the `jobs` table.
- One asyncio worker runs inside the FastAPI process (started in the lifespan hook). It claims work with `SELECT … FOR UPDATE SKIP LOCKED` and runs with `JOB_CONCURRENCY=1`, because the 24 GB RAM budget can't hold two Docling or LLM runs at once.
- CPU/GPU-bound steps run in `asyncio.to_thread`.
- On startup, **every** `running` job goes back to `queued`, or to `failed` once `attempts` reaches `MAX_JOB_ATTEMPTS = 3`. The only worker lives in this process, so at startup nothing can still be running.
- On shutdown the running job is cancelled and re-queued with its attempt count unchanged (Phase 39: jobs run 15 minutes, and shutdown waited for them). Start the API with `--timeout-graceful-shutdown 5`, else an open chat stream holds the server until its job ends; measured exit with a stream open: 5.9 s.
- A second worker for uploads was considered (Phase 39: a small upload waits behind a 30-minute job) and rejected: with the model loaded the machine's swap was 22 of 23.5 GB. The chat says it is waiting instead.
- A transport error or 5xx from the model server is retried twice (2 s, 8 s) inside the call, never a timeout, so one hiccup no longer re-runs a whole job. A restart or crash still re-runs it from the start (no per-field checkpoints).
- Handlers are idempotent, because a retry can find partial output from the crashed attempt:
  - Qdrant upserts use deterministic point ids;
  - `parsed/` is overwritable;
  - rendering reuses an existing `artifacts` row for the run;
  - `extract_template` reuses an existing `templates` row;
  - a job whose row was deleted meanwhile (e.g. the document) finishes without retrying and removes any output it wrote;
  - `run_mapping` recomputes every field and writes all results in one transaction; a run past `extracting` is returned unchanged.
- A failed attempt is retried after `RETRY_DELAY_S × attempts` (30 s, then 60 s), so a short Ollama outage doesn't use up every attempt; stopping the worker cuts the wait short. Errors that can't succeed on retry set `retry = False` (e.g. `ParseError`) and fail at once.
- When a job fails for good (last attempt, non-retryable error, or interrupted at startup), the worker calls that kind's failure hook so the row it owns (e.g. the document, or the mapping run for `run_mapping`) is marked `failed` too, never left in progress.
- Progress is written to `jobs.progress`; `/v1/pipe/chat` polls it to emit SSE `status` events.

**Trade-offs.** No Redis/Celery to run. Jobs stop while the API is down and resume on restart. `shortcut: single in-process worker, move to a separate worker process if API latency suffers during ingestion.`

---

## ADR-011 — Ollama `qwen3-embedding` (dense) + local BM25 (sparse); supersedes ADR-004

**Status:** Accepted

**Context.** BGE-M3 ran inside the Python process through FlagEmbedding, which pulled in sentence-transformers, peft, datasets and accelerate, and kept about 1.2 GB resident once loaded. Ollama already runs natively on Metal for the LLM and can serve embedding models too.

**Decision.**
- **Dense:** Ollama `qwen3-embedding:0.6b` via `POST /api/embed` (`embeddings/ollama.py`, `OllamaQwen3Embedder`):
  - batches of 32, `dimensions = EMBEDDING_DIMENSIONS` (1024), `options.num_ctx = 1024`;
  - only queries get Qwen3's retrieval instruction (`Instruct: Given a search query, retrieve relevant passages that answer the query\nQuery: `); chunks are embedded as raw text;
  - `dimensions` is Matryoshka truncation, so switching to `qwen3-embedding:4b` in `.env` keeps 1024-dim vectors. Any model change still needs a re-ingest: vectors from different models are not comparable.
- **Sparse:** hashed-token BM25 (`embeddings/sparse.py`, no ML model). Documents carry the BM25 term-frequency part (`k1 = 1.2`, `b = 0.75`, fixed average length 256 tokens); queries carry weight 1 per distinct term. The collection's `sparse` vector uses `modifier = IDF`, so Qdrant computes IDF from the indexed corpus. Phase 39: the IDF corpus is the search's own filter (tenant, plus the selected documents), set per query (`SearchParams.idf`, Qdrant 1.20); over the whole collection, other tenants' uploads re-ranked a tenant's chunks (25 of 208 HarbourLink queries returned a different top 8 just from indexing order).
- Qdrant, RRF fusion, tenant filters and the `doc_chunks` layout are unchanged from ADR-004. `ensure_collection` refuses a collection created with another dense size or without IDF (the fix: delete the collection, then delete and upload each document again, because re-uploading an indexed file is deduplicated). `hybrid_search` runs the same check, so search never ranks against old vectors. At startup the refusal stops the app with that message, instead of being logged as "Qdrant unavailable".
- **Chunk sizing** uses the Qwen3 tokenizer from Hugging Face (`CHUNK_TOKENIZER = Qwen/Qwen3-Embedding-0.6B`, tokenizer files only).
- **Reranker:** `BAAI/bge-reranker-v2-m3` stays optional and off by default, now on plain `transformers` (`RERANKER_DEVICE`). FlagEmbedding is removed.
- This also amends ADR-001's list of in-process ML: embeddings now run in Ollama, not in the FastAPI process.

**Trade-offs.**
- **Memory:** the model moves out of Python into Ollama rather than disappearing. Measured: 0.81 GB in Ollama at `num_ctx = 1024` (1.24 GB at the default context), against BGE-M3's 1.18 GB on MPS. Ollama also unloads it after `OLLAMA_KEEP_ALIVE` when idle. The Python process loses FlagEmbedding's dependency tree. torch stays, because Docling needs it.
- **Sparse quality:** hashed BM25 is a lexical baseline, not BGE-M3's learned weights. The Phase 3 smoke test still finds the expected chunk in the top 8 for 10 of 10 queries.
- **Dependency:** ingestion and search now need Ollama running, which they need anyway for the LLM (Phase 4).

## ADR-012 — Global template library with copy-on-use

**Status:** Superseded by ADR-014 (only the CLI-only registration rule; copy-on-use and the chat resolution order stand)

**Context.** Users want a deck or document generated from source files alone ("make a powerpoint out of this"), without uploading a template each time. Extracting a 10-slide template's IR takes about 6 minutes on qwen3:14b. Every tenant table carries `(user_id, project_id)` with a composite FK to `projects` (ADR-009), so a shared template can't live in those tables without a fake owner.

**Decision.**
- A global `library_templates` table holds the file reference, `AnchorMap` and `TemplateIR`, built once when the operator registers it with the CLI (`seed-template`). It is the third named exception to the tenant rule. It is read-only to chat and never joined to tenant rows.
- **Copy-on-use:** picking a library template in chat copies its bytes, `documents`, `templates` and `template_irs` rows into the caller's project in one transaction (`templates/library.py`, `adopt`), then starts `run_mapping` on the copied IR. Job handlers, writers, artifacts and edits stay unchanged and fully tenant-scoped.
- Registration is CLI-only. There is no admin role, and the Pipe's shared secret is not an admin credential, so no API endpoint can add or remove shared templates.
- Chat resolution order: an explicit library name or a number reply to a library list, then a confirmed uploaded template, then uploaded candidates of the requested format, then the library (one format match runs, otherwise a numbered list). The router's new `format` field narrows uploaded candidates, so a source DOCX is not taken as the template for "make a powerpoint".

**Trade-offs.**
- The template bytes and IR are duplicated per project that uses them (a few MB and a JSON row). In exchange, removing or replacing a library template never breaks a user's runs, and no handler reads across tenants.
- An IR copied into a project doesn't pick up later improvements to the library entry: re-registering under a new name is the upgrade path.
- Picking a library template whose exact bytes are already a source document in the chat returns `409`. The user fills that document by its filename instead.

## ADR-013 — Chat edits take values only from the user's message

**Status:** Accepted

**Context.** FR-14 lets users edit a filled template in chat. A `set_value` result is `populated` with `provenance = user` and no evidence, so it bypasses quote verification. The ops are parsed from the chat by the local LLM, which could put a value the user never wrote into the document.

**Decision.**
- `parse_edits` (`chat/edits.py`) rejects a `set_value` whose value does not appear in the last user message as whole words (after `normalize`), so a cut-down `1200` does not pass inside `12000`. The edit is not applied and the reply says the new value must be written in the message.
- `choose_candidate` only picks one of the verified conflict candidates, and `clear` writes the missing marker, so neither can introduce a value.
- `POST …/mapping-runs/{run_id}/edits` takes the ops directly (an API client is the user), so the check applies only to chat.
- An edit always targets the chat's latest `completed` run and creates a new run and artifact. The parent run is never modified.

**Trade-offs.**
- A paraphrased value ("make it two million" for `2000000`) is rejected. The user writes the value itself instead.
- The edit LLM sees the field list, current values and conflict candidates, which is document-derived text. It stays inside the local LLM call and is never logged.

## ADR-014 — Library templates can also be added and removed over HTTP; supersedes ADR-012's CLI-only rule

**Status:** Accepted

**Context.** The custom web UI (`frontend/`) needs a Templates page with upload, scan status and delete. ADR-012 allowed registration through the CLI only, because there was no admin role and the Pipe's shared secret was not an admin credential. In this single-operator, local deployment the holder of `PIPE_SHARED_SECRET` is the operator: the same person runs the CLI, the API and the UI.

**Decision.**
- `GET/POST /v1/library/templates`, `DELETE /v1/library/templates/{id}` and `GET /v1/library/scans/{scan_id}` are available to the bearer-secret holder (plus the usual `X-OWUI-User-Id`). The library stays global: no project in the path. The CLI keeps working and shares `templates/library.py` (`prepare`, `store`) with the HTTP path.
- Upload checks (size, type, name and file uniqueness, AnchorMap) run in the request. The IR build, which takes minutes on a local LLM, runs as a background task and is tracked by an in-memory scan record. Only an error code is stored for a failed scan, never exception text.
- Copy-on-use (ADR-012) is unchanged: picking a template copies it into the caller's project, and deleting a library template never touches adopted copies.

**Trade-offs.**
- Any user who holds the shared secret can add or remove library templates. That is acceptable only while the deployment is single-operator; a multi-user deployment needs a real admin role first.
- Scan state is lost on restart (a scan in flight is gone and the file is uploaded again); persist it if scans must survive a restart.

## ADR-015 — Hybrid bounded thinking and curated retrieval context

**Status:** Accepted

**Context.** With thinking off, extraction of rows, records and synthesized lists misses structure that a short reasoning step finds. With thinking on for every call, `qwen3` reasoning loops until the timeout (see `LLM_ENABLE_THINKING`). Retrieval handed the LLM every neighbor chunk, including near-identical ones, with no token budget.

**Decision.**
- `LLM_HYBRID_THINKING` (`openai_compat` only): the four reasoning-heavy calls ask for thinking, streamed and capped at `LLM_THINKING_BUDGET_TOKENS` reasoning events. Over the cap the stream is closed and one non-streaming, non-thinking second pass gets the partial reasoning appended to the last user turn. `mlx_lm` cannot continue an assistant turn, so the overrun becomes a second pass instead of a continuation. The second pass never re-enters the bounded path, so it cannot loop.
- Retrieval: chunks are embedded with `filename > section` context, near-duplicates (Jaccard >= 0.9) are dropped, the context is cut at `RETRIEVAL_CONTEXT_TOKENS`, query embeddings are cached (LRU 512), list items keep a `- ` prefix and running headers and footers are dropped at ingestion except their first copy (a vendor or project name repeated on every slide stays findable). Mapping sizes its chunk count from the token budget before fetching neighbors, half ranked hits and half neighbors, so the trim never drops a top hit.
- A `retrieval` and an `llm_call` log event carry ids, scores and counts only.

**Trade-offs.**
- One SSE event counts as one token; a server that batches deltas under-counts, so the cap is loose there. Ollama ignores the per-call flag.
- A cut-off reasoning costs a second request on the overrun path.
- Existing collections keep the old (bare text) embeddings until documents are re-ingested.

**Skipped.**
- Chunk overlap: heading-aware chunking plus `with_neighbors` already restores context, and overlap would add near-duplicates that the new dedup then drops.
- A date payload key: no query path filters on dates.
- A retrieval result cache: results depend on the index state, and the embedding cache removes the dominant repeated cost.

## ADR-016 — One extraction call per slide, sheet or section; thinking only for multi-row structure

**Status:** Accepted (amends ADR-015's list of thinking calls)

**Context.** A live run of a 10-slide deck (89 fields) took about 14 minutes. Every loose slot (not a table, chart, card set or numbered grid) was mapped alone: one retrieval, one extraction, often a corrective retry and a heading check, so two or three sequential LLM calls per slot. Consecutive slots on one slide repeated near-identical retrievals. Synthesis, the slot-role check and single-card records asked for bounded thinking, hit the 160-token cap and paid a second pass. Some slots also failed for structural reasons: cover-slide metadata (title, author, date) had no heading to retrieve by; a `#` count was accepted with its number from one chunk and its label from another; a tile caption token typed as a currency could never verify its own label text.

**Decision.**
- The loose fields of one unit (`_unit`: pptx slide, xlsx sheet, docx heading section) are mapped by one retrieval and one structured call, at most `MAX_BATCH_SLOTS` (12) per call. Each slot is still verified on its own by `resolve`, so nothing is populated without a verified quote. A lone loose field off the opening unit keeps the single-field path.
- Escalation only when needed: a slot that breaks a slot rule is re-mapped alone with its one corrective retry; a list that needs synthesis is synthesized; the heading check runs only for slots with different headings that received the same value; an unusable batch reply falls back to the single-field path.
- Batch retrieval merges one search per slot and one per distinct heading, cut by the `RETRIEVAL_CONTEXT_TOKENS` token budget. The opening unit always gets each source document's first two chunks (cover metadata).
- Thinking (hybrid mode) is requested only by `fill_table_rows`/chart rows and by record groups of two or more rows. Synthesis, the slot-role check, one-row records and the batch call run without it.
- A `#` count needs its number and its own label in the same chunk.
- In a card, a typed token with no ordinal beside a numbered value token is the card's caption and is `text`. Table header cells without tokens are dropped from the IR by code. A pptx text box carries `fit_chars`, a soft length hint for the prompt only: never a constraint, a warning or a cut.

**Trade-offs.**
- A batch prompt shares one context: a slot whose evidence is outside the merged context is missing where a single-field retrieval might have found it. The per-slot searches feed the merge to limit this.
- Column positions in a sideways source table are still read by the model; code checks only that the label and the value share a chunk.
- Existing template IRs keep the old types and no `fit_chars` until the template is extracted again.

**Skipped.**
- Batching card sets and numbered grids with the loose slots: they already map in one call per group.
- Writing `fit_chars` into `constraints.max_chars`: it would trigger synthesis and `max_chars_exceeded` warnings for estimates.

## ADR-017 — templates/ is the library's source of truth

**Status:** Accepted. Amends ADR-014: uploads and deletes go through the folder.

**Context.** The library lived only in the database and blob storage, so a template could be added through the UI or the CLI with no durable, reviewable source, and a changed extraction (a new IR builder) could not be applied without re-uploading every template by hand.

**Decision.**
- `TEMPLATES_DIR` (default `templates/`) holds the library files. At startup and on `POST /v1/templates/sync` a background sync adds new files, re-extracts files whose bytes changed or whose row has an older `ir_builder_version`, and prunes rows whose file is gone (system-design § 5.1).
- `POST /v1/library/templates` saves the upload into the folder (`409` if the name exists) before the scan; `DELETE` removes the row, the blob and the file. A later sync therefore finds file and row equal and keeps them.
- A missing `TEMPLATES_DIR` disables the sync instead of pruning.
- One `asyncio.Lock` serializes the sync and upload scans.
- The CLI `reset-library` empties the table and blobs; it leaves the folder alone.

**Trade-offs.**
- Scan state is in memory and the lock is per process: a restart loses a running sync (the next start retries) and two backend processes would race.
- Copies already adopted into a chat keep the IR they were adopted with; use a new chat to pick the re-extracted template.
- Files skipped for duplicate bytes or a name clash show only in the log counts, not in the UI.

## ADR-018 — `derived` fields: aggregates computed in Python over structured rows

**Status:** Accepted (Phase 24). Narrows ADR-007 for computed figures: a value computed by code from complete, verified rows may be `populated`; an LLM-computed figure stays `partial`.

**Context.** Totals, net movements, counts and category breakdowns are printed nowhere in a source, so a verbatim quote cannot state them. Before Phase 24 such a slot was `synthesis`: the LLM did the arithmetic and `derived_in_quotes` accepted only `a = b ± c` over two quoted numbers, always `partial`. A sum over 40 statement rows could not be filled at all, and LLM arithmetic is a fabrication risk. Phase 23 gave every table chunk its structured rows (`ChunkPayload.rows`, ids `P1-T2-R04`).

**Decision.**
- `IRField.mode` gains `derived`; `IRField.derivation` (optional) holds `{op, column, minus, where, tag, group_by, top_n, exclude_rows}` (`tag` keeps only `CR` or only `DR` cells) with `op` in `sum | diff | count | min | max | group_sum`. The IR builder only classifies `mode`; it cannot see source headers.
- At mapping time a `derived` slot reads **every** table chunk of the run's documents (`QdrantStore.table_chunks`, tenant-filtered), not the retrieval top-k, so no row is lost to ranking. When the IR has no `derivation`, one schema-constrained LLM call binds it: it picks a table id and exact column headers from the real header list (with the first and last rows shown, row ids included). The LLM never sees or returns a computed number.
- Python validates the binding (table and headers exist, `op` fits `expected_type`), parses each cell with the column's number convention (European `1.829.914,84 $`, US `1,829,914.84`; one ambiguous convention fails closed), treats `DR`/`CR` as tags, not signs (`diff` without `minus` is `Σ CR − Σ DR` and fails closed on an untagged cell; a column mixing `CR` and `DR` without a `tag` filter, and an accounting negative in parentheses, fail closed), and computes with `Decimal`; the exact `Decimal` is stored, never the rendered text re-parsed.
- Fail closed to `missing` (existing reasons, log codes only): no table or column (`no_relevant_chunks`), binding not found (`not_found_by_llm`), row ids not contiguous `R01..Rn`, a cell with two numbers or unparseable digits, a plain-text-split table chunk adjacent to the bound table (`evidence_failed_verification`).
- Every row used is cited: one `Evidence` per row, `quote` = the row's verbatim line in the chunk, new optional `Evidence.row_id` (`P1-T2-R04`). The result is `populated` with typed confidence.
- `IR_BUILDER_VERSION` 4 → 5.

**Trade-offs.**
- The binding is an LLM choice (which table, which columns), checked only for existence, the same trust level as choosing which quote to extract. A wrong-but-real column gives a wrong-but-real total; the cited rows make it reviewable.
- Printed total, subtotal and carried-forward rows are detected arithmetically (`derived.summary_rows`, no keywords, any language): over each value sequence an op aggregates, a row equal to the sum of the values since the previous such row, or to the sum of all values before it (each over at least two values), is a summary row. `compute` then fails closed with `summary_row`; it never auto-excludes (excluding a genuine row would give a wrong but verified total). An LLM binding gets one corrective re-binding naming the flagged row ids so it lists them in `exclude_rows`; a second `summary_row` or any failure is `missing(evidence_failed_verification)`, and so is a preset derivation (it cannot name row ids). Trade-off: a genuine row that coincidentally equals the running or cumulative sum makes the slot missing; a count over a text column is not checked. An `exclude_rows` id is accepted only if `summary_rows` flags it when run with no exclusions (else `exclude_unverified`, `missing`), so a binding cannot drop a genuine row; trade-off: a non-sum row the binding rightly skips (an opening balance printed in an amount column) makes the slot missing.
- One table per slot: a logical table split into tables with different headers (not joined by Phase 22) is aggregated per table only.
- Documents ingested before Phase 23 have no `rows`; their derived slots are `missing` until re-ingest.
- Phase 27 follow-up: the chunker tags each `TableRow` with `row_role` from an EN/ES phrase list (`carry_forward`: brought/carried forward, saldo anterior, …; `total`: total, total charged, subtotal, suma, …; a single-word phrase must be the whole cell; `total` only when every other non-empty cell is an amount, so a dated `TOTAL` merchant row stays `data`). `derived._kept` skips non-`data` rows before aggregating, and an `exclude_rows` id of such a row is accepted. Reason: a one-value table (`Fees` + `Total charged`) cannot be caught arithmetically and summed twice. Arithmetic `summary_rows` stays the fail-closed backstop for untagged totals in other languages or wordings. Trade-off: an undated genuine row whose only text cell is a total phrase is skipped. Documents ingested before Phase 27 read every row as `data` until re-ingest.

- Phase 37 follow-up: (1) a status cell under a status key the template prints (`On track ≥ target · At risk within 5% · Off track > 5% from target`, `IRField.status_rule`) is computed by code from its row's `populated` target and actual, `populated` only when the target's quotes state the limit's direction (minimum/maximum), else `partial`; a stated status is never overwritten. (2) A `derived` slot no table answers (binder infeasible, or no table at all) falls back to the verified extractive path, at most `partial`: its figures sit in prose and no code ranked or summed them; a table that failed its computation stays `missing`. (3) A `category · detail` delimiter needs to be in ¾ of the cells, not all; a whole-cell label is `partial`; with no group column named, a repeating non-date column wins, then the delimited one (dates repeat but are no category). (4) Rows copied into two template rows, or one figure in two cells of a row, are `partial` (`_copied_records`, `_keyed_rows`), and a value restating its own slot spec is rejected (`echoes_spec`); a ranked breakdown whose filter leaves one group has the filter dropped by code and is `partial` (`where_one_group`). See system-design § 7.9.
## ADR-019 — Ranked derived slots, deck-wide numeric role guard, amount-in-identifier-column rejection

**Status:** Accepted (Phase 25). Extends ADR-018 (`derived` ops and IR classification) and the Phase 21 slot-role check.

**Context.** A live run of a finance deck (`finance_test.pdf`) after Phase 24: slide 2's net movement took the closing balance and the closing balance went `missing` (the same number filled two roles on different slides, which the per-slide role check never compared); slide 4's Reference column was filled with amounts copied from the neighbouring amount column; slides 5 (category breakdown) and 6 (largest payments and receipts) were `missing` because every IR slot was classified `extractive`, though no source states a k-th largest row or a category total.

**Decision.**
- Role guard: typed slots (`number`, `currency`, `percent`) are grouped by canonical number across the whole deck (`"$ 402.031,45"`, `"402.031,45 $"` and `402031.45` are one group), then checked together as before. Dates stay per slide.
- IR builder: a number or currency slot whose label or id names a net movement (EN/ES term set) is forced to `derived`. A numbered slot (`receipt_date_2`, `category_1_amount`) whose label, id, section path or context holds a ranking or breakdown word is forced to `derived` when its numbered group (first id word, slot number) holds a number or currency slot (`_ranking_slots`); a text-only list is left alone.
- Derivation: new `op` `top` (the k-th largest row by magnitude of `column`; `tag` `CR`/`DR`; the slot takes the `pick` cell, default `column`); `group_sum` gains `group_sep` (the category is the cell text before a separator, for description-prefix categories) and `rank` (the k-th group's label or sum). `rank` is set by code from the field id's slot number for ranking slots only, never by the LLM. A signed column with no tag and both signs fails closed (`mixed_tags`); `rank` above the row or group count is `rank_out_of_range`.
- Rank consistency (`engine._check_ranks`): the cells of one record (slide, first field id word, number) must cite the same rows, and two ranks must not cite identical rows, else the cells are `missing` (code `rank_mixed`).
- Amount in an identifier column: a `text` slot or table/grid column whose header names an identifier, reference, description or date kind rejects a pure amount (`verifier.is_amount`, code `amount_in_text_column`). The group's escalation retry receives the rejection notes. Ambiguous words (account, card, details) are not in the word list.
- `IR_BUILDER_VERSION` 5 → 6.
- Phase 26 follow-up: `IR_BUILDER_VERSION` 6 → 7; directional totals, largest singletons and category grids with text-typed amounts are forced to `derived`; `derivation_intent` fixes op and tag from the names (the binder keeps the columns), the role check compares role keys, and the group query carries a CR/DR hint. See `docs/system-design.md` (Direction rules).
- Phase 28 follow-up: `IR_BUILDER_VERSION` 7 → 8; a label and its amount in a numbered grid are both `derived` when either names the ranking; code resolves bound headers and the amount and group columns from the table structure and binds a ranked `group_sum` series once (`rank_tied`, `column_ambiguous`, `group_ambiguous` fail closed). See `docs/system-design.md` (Column resolution).
- Phase 29 follow-up: `IR_BUILDER_VERSION` 8 → 9; narrative text slots (note, insight, recommendation) are forced to `synthesis` and directional counts to `derived` `count`; a `group_sum` with no category column groups by LLM-assigned row labels (`Category (assigned)`), always `partial`; balance columns are never summed, ranked or counted.

**Consequences.**
- More binding LLM calls: one per ranked cell (each cell of a ranked record is its own derived slot).
- The net-movement terms, ranking words and identifier header words are English/Spanish lists (`shortcut:` comments in `ir_builder.py` and `engine.py`); another language needs words added.
- Templates must be re-extracted at version 6 (the sync does it); IRs stored at 5 keep their `extractive` classification until then.
- Rank rejection is all-or-nothing per record: a binding that disagrees on one cell loses the whole row, never mixes rows.

- Phase 37 follow-up: the deck-wide numeric role check is skipped for a group whose distinct verified quotes state the number at least once per slot (`engine._stated_times`): three stage counts of `3` on one tracker line are three statements, not one value in three roles. One stated `3` in several slots is still checked.
- Phase 38 follow-up: (1) a numbered pptx grid inherits the ranking heading above its column labels (`ir_builder._grid_headings`, slide geometry), so LARGEST RECEIPTS/PAYMENTS grids are ranked `top` slots even when the IR model writes shape names into `section_path`; (2) the binder's direction stated as a `where` on no header (`{"tag": "DR"}`) is folded into the tag, a contradicting one is `intent_mismatch`; (3) `exclude_rows` of the other direction than the tag are ignored (the tag drops those rows), a same-direction exclusion still fails `exclude_unverified`; (4) an intent-less `derived` balance slot is `extractive` (a stated figure, never a column aggregate). Rejected: netting `mixed_tags` (still a wrong figure for a balance), auto-dropping any unverified exclusion (a genuine row would change the k-th row). See system-design § 7.10.
- Phase 39 (narrows ADR-007 for the deck's own words): a slot no source fills may take the template's own text, `partial`, `provenance = template`, no evidence: an agenda built from its slide's headings (user decision) and a card caption keeping its label. It is never counted as a source fact and never `populated`. Keyed template tables are matched to one source table and rated card sets to a rating sentence by one call each that only names ids, headers or verbatim phrases; code reads, converts and cites every value. Rejected: Postgres pgvector/tsvector retrieval (Qdrant hybrid dense + BM25 with RRF already runs, ADR-011, and guardrail 1 keeps vector access in `qdrant_store.py`); thinking on every first-pass records call (live: twice the time, no gain on the risk cards); one records call over a whole risk card set (live: worse). See system-design § 7.11.

## ADR-020 — Accuracy loop measurement rules (Phase 39)

**Status:** Accepted (Phase 39, iterations 4+). Keeps ADR-004's reranker optional and off; extends ADR-019's Phase 39 note.

**Context.** The accuracy loop on three live documents (qwen3 14B only) needed retrieval and verification choices settled by measurement, not by one live run (finance variance is +-5 populated on identical inputs).

**Decision.**
- BGE reranker stays OFF. Offline recall bench over 209 gold-evidence slots: RRF MRR 0.513 vs RRF+BGE 0.473 (worse on 83 slots, better on 69), +0.42 s/query.
- Per-slot `top_k` is NOT reduced: R@4 0.70 vs R@8 0.85.
- An embedding topic verifier is rejected: no threshold separates wrong from correct chunks (T=0.1 rejects 13 correct to catch 2 wrong). Topic scope stays a prompt rule.
- Slot queries drop template shape names (`engine._query_path`): R@4 0.703 -> 0.732, MRR 0.509 -> 0.530, noise floor 0.
- One local model for every call: Qwen3-14B (served by `mlx_lm` as `mlx-community/Qwen3-14B-4bit`, the same model as Ollama `qwen3:14b`).
- Gold files (`data/parser_eval/gold_*.json`, local) gain a `by_design` key for slots whose `partial` status is the guardrail-correct outcome; they are scored apart from avoidable slots.
- Repeated cards and numbered list rows get one passage-assignment call before extraction (`passage_assign.md`): passages 1-to-1, contested passages dropped from all claimants, assigned rows extracted from their passages only, `passage_taken` guard; an assigned row's missing cells fall back to the normal path (the whole row is re-mapped, only its missing cells take the result); a long `date_period` value narrows to its one period only with a period cue word.
- Passage assignment, measured on saved live specs replayed against the same model (`data/parser_eval/scripts/replay_assign.py`, local): passages stay in retrieval-rank order (document order fixed the key messages but broke the insights: the model favours the first passages, so rank order puts the relevant chunk first); the unit title goes into the spec, never into the retrieval query (a title-prefixed query pulled worse candidates live); rows without a context are open slots ("never guess" scoped to rows naming an item: the model otherwise assigned no list row at all); keyed numbered stage slots (`[# N]` under distinct headings) were tried as a set and reverted (live: one stage fixed, two broken).
- Rejected alternatives: a hint-only assignment (the passage named in the records prompt, a post-check on the quote) keeps the full context that causes the bleed; the assignment reply used directly as the extracted value skips typed extraction and verification.

**Consequences.**
- Recall figures come from the offline bench, so they do not move with live-run variance; a regression claim still needs a control run.
- Re-measure when the embedding model, chunking or the gold set changes.

## ADR-021 — Speed work: prompt compression and lower think cap reverted, check memo kept (Phase 39 Phase 2)

**Status:** Accepted (Phase 39, Phase 2). Extends ADR-020.

**Context.** After accuracy was clean, the speed pass looked for fewer or cheaper LLM calls on the three live documents (Qwen3-14B-4bit on MLX), with no accuracy regression allowed.

**Decision.**
- Keep `check_memo`: byte-identical candidate, row and role check prompts are answered once per `map_fields` run (temperature 0, run-scoped). Live `_c2` wall-clock: HarbourLink -7%, finance -3%, procurement +4% (within run noise).
- Revert prompt compression of `field_extract`, `slot_values`, `slot_records`: only 3-6% fewer words (about 1-2% prefill).
- Revert the think cap 768; `STRUCTURED_THINK_TOKENS` stays 1024. The combined run (`_c1`) regressed HarbourLink wrong 5 to 12 and procurement avoidable 1 to 8. Replay: 512 changed 4/15 passage assignments, 768 changed 1/15.
- `passage_assign.md` is not compressed (changed 4/15 assignments).
- No skip of the assignment call for one row / one passage (the model may legitimately leave a row out).

**Consequences.**
- Prefill is dominated by the chunk context, not the instructions, so the lever is fewer calls, not smaller prompts.
- Pros of the memo: no accuracy effect (same prompt, same answer), small gain. Cons: gain only where prompts repeat; run-scoped, so no cross-run saving.
- Re-measure speed ideas with a control run (live variance is +-5 populated on finance).

## ADR-022 — Corrective retries, borrowed-passage guard, and the row check left as is (Phase 39)

**Status:** Accepted (Phase 39).

**Context.** A risk card's action slot took owner and due-date cells; the thinking retry moved the right sentence there but was discarded for filling no more cells, and the full-retrieval fallback then borrowed another card's sentence. A second case: the row check drops a table row whose status cell reuses a sibling heading's word.

**Decision.**
- Keep a retry that moves a value of a row into that row's rejected cell (`_value_moved`); reject text values that borrow another row's passage. Rejected: always preferring the retry (drops good cells), merging both passes (one sentence in two slots).
- The row check is unchanged. Measured on a 20-case battery on the live model: the original prompt is wrong on 5; four added wordings never kept the live row (2 to 6 wrong); sending no sibling headings keeps it but passes 5 rows that must be dropped (mostly tables split by status). None is accepted.

**Consequences.**
- One card action is recovered; HarbourLink upcoming-award row 3 stays `missing`.
- Replays and benchmarks need an otherwise idle model server: overlapping requests changed verdicts.
- Candidate passages follow the source's own units: a figure card's candidates state a digit (a KPI row had taken a definition sentence, then another measure's amount from the fallback), and a bullet is one passage (its second sentence had taken the next item's row). Rejected for the risk cards after replay: dropping heading lines (one card lost its correct action) and two per-slot prompt wordings (no gain over the current prompt).
- A caption line is never the answer of a content slot: seen twice in four runs as a `populated` wrong value; a forced-reply check showed the retry recovers the real sentences.
- Speed: no change. The model is about 99% of runtime; no two LLM requests of a run are identical; `mlx_lm.server` reuses prompt prefixes but consecutive calls never share a chunk list (reordering prompts would save about 1% and change every answer); every thinking-retry reason rescues 14-35% of the time over 43 logs; overlapping requests change outputs, so no parallel calls.
- Follow-up, all rejected after measurement (no code change):
  - DOCX bold paragraphs as headings (the HarbourLink source has no heading styles, so 17 of 18 chunks carry the title). Chunks became section-aligned, but with at most 8 retrieved chunks the context per call fell 18% (3546 to 2901 tokens) and the gold score went from 66 correct / 2 wrong to 53 / 10. The gold passages of the open failures were mostly retrieved already, so headings had little to repair.
  - Row check with single-count tiles removed from the sibling headings: keeps every valid row of a 27-case battery but passes 3 invalid rows (today 1). Naming those headings as counts worked with one wording only, and near-synonyms lost the target row: not a generalisable rule.
  - Marking a text card's cell `populated` on its own quote: in saved runs the `partial` it replaces held a wrong value 48 times (HarbourLink) and 11 times (finance).
- Second round (the three documents reproduced run `_n3` on all 297 slots twice, 248 calls, 3483-3634 s, so about 4% of runtime is noise):
  - Filling a missing count tile by aligning the sibling tiles to a source list: rejected. The sibling-agreement check passes by elimination, so an unrelated line in the empty position was taken; the candidate check rejects the correct rewordings too.
  - Speed: no request repeats on any document (nothing to cache); writing replies is about 80% of fast-call time; parallel requests are slower (68 s sequential, 77 s with 2, 88 s with 4) and change replies; a compact-JSON instruction is 39% faster on synthesis only because it writes a third fewer items, which the gold score does not measure: rejected. A plain sequential repeat changed 2 of 8 replies, so removing or reordering calls needs a full gold run.
  - Kept: the borrowing check ignores bullet sentences under 20 characters (a neighbour's "Done." demoted a correct value).


---

## ADR-023 — Where output variation comes from, and what we fix (Phase 39)

**Status:** Accepted (Phase 39).

**Context.** The same documents sometimes mapped to different text. Two causes were isolated, each with the other held constant.

1. **Retrieval depended on the whole collection.** BM25 IDF was computed over every tenant's points. With the model made deterministic, running the three documents in the opposite order changed 60 of 297 slots (HarbourLink 63 correct / 2 wrong when indexed first, 55 / 6 when indexed last).
2. **`mlx_lm.server` reuses prompt prefixes.** Over 31 captured requests: an empty cache and an exact repeat gave identical replies (0 differ); after another request that shared part of the prefix, 4 differed. Decoding is greedy, so the difference is in the numbers: the shared prefix's KV state comes from another prefill split. Sampling, seeds, concurrency (calls are sequential) and parsing/chunking are not involved.

**Decision.**
- Compute IDF over the search filter (ADR-011). It fixes cause 1 in the product; scoped IDF was no slower on 50,000 points.
- Do not turn the server's prompt cache off by default. With it flushed before every call, both document orders agreed on all 297 slots, but HarbourLink fell from 66 to 63 correct and a run took about 10% longer. An operator who needs identical output starts the server with `--prompt-cache-size 0` (the flag itself was checked to store nothing; the runs emulated it by flushing).

**Consequences.**
- With the cache on, output is repeatable only for the same request history: the same run order reproduced 297 of 297 slots four times. A different history can change near-tie answers, including a wrong one: in one run `statement_start_date` took the page header's issue date with a verbatim quote (also seen in two earlier logs).
- Benchmarks must say their cache mode and run order.

---

## ADR-024 — Phase 40 speed work: no code change adopted

**Status:** Accepted (Phase 40). Extends ADR-021 and ADR-022.

**Context.** Goal: shorten the three-document run without losing Phase 39 accuracy, on the same model server (no new model, runtime, worker or server flags). Control run `_y1` (code `645a078`), seconds: LLM 3262; parse and chunk 16.1; query embedding 11.0; Qdrant search 3.9; chunk embedding 2.1; render 0.7. The model is about 99% of the run.

**Measured and rejected.**

| Lever | Gain expected | Result |
|---|---|---|
| Ban newline tokens (`logit_bias`) on non-thinking JSON calls: 23% of reply tokens are indentation | about 9% | Replies ran away to the 8192-token cap; the run took 75 min against 55 min for the control, with HarbourLink and finance scores below the control. Parsed content also differed in 2 of 6 paired replays. |
| `derive_bind` prompt with the tables before the slot (prefix reuse) | about 1.5% | Cached prompt tokens 29% to 59%, but 14 s of 3425 saved (inside the 4% noise) and one derived slot changed. Tested in the same run as the newline ban, which cannot alter these single-line replies. |
| Larger `mlx_lm` prompt cache | about 99 s (3%) | Not tried: needs a server restart; inside noise. |
| Concurrent requests (continuous batching) | unknown | Not tried: `mlx_lm.server` batches only without `--kv-bits`, which means a restart and more KV memory on a machine with swap nearly full. |
| Skip escalation retries | up to 11% | Not tried: across saved runs they change the status in 11% (`missing_column`) to 41% (`high_score_miss`) of cases. |

**Decision.** No change to `src/`. Keep the browser coverage added in this phase.

**Finding: the baseline is not reproducible today.** The unmodified code no longer scores the Phase 39 closing numbers (see roadmap Phase 40). Inputs and template fields are identical. A request replayed with an emptied cache now gets a different reply than the same request did in the flushed run `_u1` (7 of 16 identical), and today's replies repeat among themselves, in the same long-running server process. No cause was identified. Whether this phase's own experimental requests (`logit_bias`, reordered prompts) left the server in a different state is not established. After a restart (same `mlx`, `mlx-lm`, tokenizer and weights; `transformers` 5.24.1 to 5.27.0) 9 of the 16 replies matched `_u1`, and run `_z1` scored between `_v1` and `_y1`: the same code has given 2, 10 and 4 wrong HarbourLink values.

**Consequences.**
- Compare a candidate only with a control run made the same day.
- One run is not a baseline: a "no new wrong slot" gate needs a same-day control, and a difference of a few slots on HarbourLink is within what unchanged code produces.

## ADR-025 — Pinned model-server versions; cold-cache replay is the drift check

**Status:** Accepted (Phase 41). Extends ADR-023 and ADR-024.

**Context.** ADR-024 saw replies to unchanged requests drift, and a server restart moved `transformers` from 5.24.1 to 5.27.0: the start command pinned only `mlx-lm`.

**Decision.** The documented start command (`.env.example`) pins `mlx-lm` 0.32.2, `mlx` 0.32.5, `transformers` 5.27.0 and `tokenizers` 0.23.3, with the flags of the running server (`--prompt-cache-size 2 --prompt-cache-bytes 1G --kv-bits 8`). Before a candidate is compared with a control run, 16 saved requests are replayed with the prompt cache emptied before each (`data/parser_eval/scripts/replay41.py TAG`).

**Measured.** Two passes in one server process gave identical replies, 16 of 16. Against the `_z1` run (an earlier process, same library versions): 15 of 16. The one difference started from an empty cache in both, so the prompt cache does not explain it.

**Limits.** No cause is identified for the drift of ADR-024. A pass after a server restart has not been run. Pinning removes one variable; it does not show that replies are stable across processes.

## ADR-026 — fp16 KV cache is faster but not adopted; replay across restarts

**Status:** Accepted (Phase 42). Extends ADR-024 and ADR-025.

**Context.** `mlx_lm.server` batches requests only without `--kv-bits` (ADR-024 left this untried). The run uses about 249 sequential calls; no call could be skipped with identical output.

**Measured.** kv8 (current flags) against fp16 (the same server without `--kv-bits 8`):

- 23 requests over 5,000 tokens, cold cache: 562 s vs 455 s; 16 of 23 replies identical.
- 16 spread requests, cold: 194 s vs 161 s.
- Concurrency 1/2/4 on 16 consecutive requests: kv8 189/181/178 s, replies identical (the server queues); fp16 152/143/failed s. At 2 one reply changed. At 4 the Metal GPU ran out of memory and the server's generation thread died.
- Full three-document run with `--prompt-concurrency 1 --decode-concurrency 1` (tag `_fp1`) against the same-day control `_z1`: mapping 3019 s vs 3588 s (-16%); server footprint peak 15 GB (kv8 process: 14 GB).

Correct / wrong / missing / avoidable partial, `score39.py ... strict`:

| Document | Control (kv8) | fp16 |
|---|---|---|
| HarbourLink | 64/4/5/2 | 63/7/4/1 |
| Procurement | 75/0/0/1 | 76/0/0/0 |
| Finance (plus 2 partial by design) | 98/0/2/0 | 97/1/2/0 |

Fabricated citations 0 and conflicts 0 in both. Of the 8 wrong fp16 values, 6 were also wrong in an earlier kv8 run; `compliance_risk_description_4` and `decisions_required_next_steps` were not wrong in `_v1`, `_y1` or `_z1`.

**Decision.** Keep `--kv-bits 8`: the gate is no new wrong value. fp16 stays an option for an operator who accepts that trade; then `--prompt-concurrency 1 --decode-concurrency 1` is required.

**Replay** (16 cold-cache requests, `replay41.py`). The original server process matched itself 16/16. Three later restarts with the same weights, libraries and flags matched each other 16/16 but only 12/16 against the original process. Cause not identified. So replies are not guaranteed to survive a restart, and a control run must come from the same server process as the candidate. This closes the open post-restart pass of ADR-025.

**Also rejected, not measured.**

- Caching model replies by request hash: does nothing for a first run, adds a new store of document text, freezes wrong answers.
- Retrieval caching: under 5 s of about 3,400 s.
- A silent-stream watchdog in the UI: inline answers send no keep-alive.
