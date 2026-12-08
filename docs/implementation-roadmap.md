# Implementation Roadmap

Work only on the current phase. A phase is **done** only when every exit-gate command passes and its real output is pasted into the phase PR or commit message. Never edit a completed phase's code without a stated cause (bug, failing gate, or a doc change in the same commit).

## Per-phase checklist (every phase)

1. `/ponytail full` active.
2. `/ecc:plan`: plan the phase against these docs; wait for approval.
3. `/ecc:tdd`: failing test first, then implement. If not installed, use the `ecc:tdd-workflow` skill.
4. `/ecc:code-review`.
5. `/ecc:verify`: run the exit gate. If not installed, use the `ecc:verification-loop` skill.
6. `/ecc:update-docs`: docs and code must agree.
7. `/ponytail-review` on the phase diff.
8. Phases 5 and 12 only: `/ponytail-audit` on the whole repo.

Common gate for every phase ≥ 1: `uv run ruff check . && uv run ruff format --check . && uv run pytest tests/unit` green.

## Status

| Phase | Name | Status |
|---|---|---|
| 0 | Architecture & source-of-truth docs | **Complete** |
| 1 | Foundation, infrastructure & database | **Complete** |
| 2 | Ingestion, storage & Open WebUI integration check | **Complete** |
| 3 | Embeddings & vector store | **Complete** |
| 4 | LLM gateway & grounded Q&A | **Complete** |
| 5 | Template intelligence (Anchor Map + IR) | **Complete** |
| 6 | Mapping engine | **Complete** |
| 7 | Surgical writers & artifacts | **Complete** |
| 8 | Open WebUI Pipe & chat orchestration | **Complete** |
| 9 | Template library | **Complete** |
| 10 | Universal mapping fixes | **Complete** |
| 11 | Conversational edits & run versioning | **Complete** |
| 12 | Hardening, evaluation & audit | **Complete** |
| 13 | Universal accuracy: number formatting & cross-slide facts | **Complete** |
| 14 | Card context & 32k retrieval budget | **Complete** (live-tested; `main` at `1a3b6b4`) |
| 15 | Row-grouped table extraction | **Complete** (live-tested; `main` at `1a3b6b4`) |
| 16 | Grounded synthesis for summary & finding fields | **Complete** (live-tested; `main` at `1a3b6b4`) |
| 17 | MLX provider, token scanner fix, tile-card & numbered-list grouping | **Complete** (on branch, awaiting live test) |
| 18 | Native PPTX chart population & generation | **Complete** (on branch, awaiting live test) |
| 19 | Extraction edge cases, conflict API & custom web UI | **In progress** (branch `phase-19-custom-web-ui`) |
| next | Universal extraction & mapping accuracy | all four gaps addressed in Phases 13-16; Phases 17-18 follow the Phase 14-16 live test |

---

## Phase 0: Architecture & source-of-truth docs

- **Entry:** empty repo.
- **Deliverables:**
  - `README.md`, `CLAUDE.md`;
  - `docs/requirements.md`, `architecture.md`, `system-design.md`, `data-model.md`, `api-specification.md`, `implementation-roadmap.md`, `development-guidelines.md`, `testing-strategy.md`, `DECISIONS.md`.
- **Exit:**
  - Names are consistent across all 11 files (grep check);
  - `TemplateIR` and `FieldMappingResult` JSON schemas are present;
  - isolation rules are stated for PostgreSQL and Qdrant;
  - `git status` shows only `.md` files.
- **Checkpoints:** `/ponytail-review` of the docs (findings 1–10 applied).
- **Status:** Complete. The name check passed, and only `.md` files are committed.

## Phase 1: Foundation, infrastructure & database

- **Entry:** Phase 0 merged.
- **Deliverables:**
  - `pyproject.toml` (uv, Python 3.12, ruff, pytest, pytest-asyncio), `.gitignore` (`.env`, `data/`, `.venv/`, `.DS_Store`, `tests/eval/report.json`), `.env.example`;
  - `docker-compose.yml` (Open WebUI pinned tag, `postgres:16`, Qdrant pinned tag; volumes under `./data/`; Postgres and Qdrant bound to `127.0.0.1`);
  - `core/` (`Settings`, JSON logging with redaction, `AppError` + handlers, bearer auth + `X-OWUI-User-Id` dependency, HMAC signing). `TenantContext` moves to Phase 2, where the first child-table query needs it;
  - `db/` models for all 7 tables and the first Alembic migration;
  - `db/repo.py` tenant-scoped base queries;
  - `storage/` `StorageBackend` + `LocalStorage`;
  - `GET /v1/health`, `POST/GET /v1/projects`, `GET /v1/projects/{project_id}`.
- **Exit:**
  - `docker compose up -d` shows all services healthy;
  - `uv run alembic upgrade head` succeeds;
  - `curl 127.0.0.1:8000/v1/health` reports `postgres: ok, qdrant: ok`;
  - `uv run pytest tests/unit tests/security -m "not llm"` passes, including: 401 without bearer, 404 for another user's project, user_id regex, storage write-once, and signing round-trip/tamper/expiry.

## Phase 2: Ingestion, storage & Open WebUI integration check

- **Entry:** Phase 1 done.
- **Deliverables:**
  - `ingestion/` (Docling parser for pdf/docx/pptx with RapidOCR, native parsers for xlsx/csv/txt/md, structural chunker);
  - `core/tenancy.py` `TenantContext` + project-scoped dependency (404 for non-owners);
  - `jobs/` worker (SKIP LOCKED claim, startup re-queue of all `running` jobs, progress, idempotent retries) and the `ingest_document` handler;
  - document endpoints (POST/GET/list/DELETE without the Qdrant step), `GET …/jobs/{job_id}`;
  - fixture corpus `tests/fixtures/sources.py`: builds one file per format at test time (incl. an image-only PDF for OCR), so no binary fixtures are committed;
  - ✅ **Open WebUI integration check** (done; results in [architecture.md § 5](architecture.md#5-open-webui-pipe-design)) against the pinned Open WebUI image (manual, using a throwaway Pipe in Open WebUI's function editor; no Pipe code is committed before Phase 8):
    1. how a Pipe reads uploaded file bytes from `__files__` (field names, storage API or path);
    2. whether `BYPASS_EMBEDDING_AND_RETRIEVAL=true` is the right setting name and actually stops Open WebUI injecting its own RAG context into Pipe requests;
    3. what `__files__` contains per turn (current message only, or the whole chat);
    4. ~~that the container reaches the native backend at `host.docker.internal:8000` while it binds `127.0.0.1`~~ (verified in Phase 1, see architecture.md § 5).
- **Exit:**
  - Chunker unit tests: metadata correct per format, tables as separate chunks, no chunk over 512 tokens, contiguous `chunk_index`;
  - integration test: upload → job `succeeded` → `parsed/{document_id}.json` exists;
  - dedup test;
  - 415/413 tests;
  - Open WebUI check results (real output or screenshots) recorded in [architecture.md § 5](architecture.md#5-open-webui-pipe-design). Any deviation is fixed in ADR-002, `api-specification.md`, and `docker-compose.yml` in the same commit.
- **Scope boundary.** Phase 2 has no embedding step, and nothing stands in for one. The job ends after parse + chunk with `result = {page_count, chunk_count}`, and the document stays `parsing`. Phase 3 adds embed + upsert and the `indexed` transition.

## Phase 3: Embeddings & vector store

- **Entry:** Phase 2 done.
- **Deliverables:**
  - `embeddings/ollama.py` (Ollama `qwen3-embedding` dense, batch 32) + `embeddings/sparse.py` (BM25), `embeddings/reranker.py` (lazy, flag-gated); ADR-011 replaced the original BGE-M3 plan;
  - `vector/qdrant_store.py` (collection bootstrap with named vectors + payload indexes, upsert, hybrid RRF search, tenant-filtered retrieve/delete);
  - `mapping/retriever.py`;
  - ingestion completes to `indexed`; DELETE removes points.
- **Exit:**
  - `tests/security/test_qdrant_isolation.py`: user B's searches, retrieves, and deletes see 0 of user A's points, across the matrix (same project id / other user, etc.);
  - retrieval smoke test on fixtures: the expected chunk is in the top 8 for 10/10 seeded queries.

## Phase 4: LLM gateway & grounded Q&A

- **Entry:** Phase 3 done.
- **Deliverables:**
  - `llm/gateway.py` (`OllamaClient` on native `/api/chat`, `OpenAICompatClient`, JSON-schema output + 1 retry; `AnthropicClient` planned, ADR-005);
  - `mapping/verifier.py` (normalize, quote check, typed-value check);
  - `chat/qa.py`;
  - `POST /v1/projects/{project_id}/query`.
- **Exit:**
  - Verifier unit tests (exact, whitespace/quote normalization, wrong chunk, cross-tenant chunk, too-short quote, typed value absent);
  - `uv run pytest tests/eval -m llm -k qa` passes: 0 unverified citations returned, and "not found" for every unanswerable question in the set.
- **Status:** Complete. Eval with `qwen3:14b` on 15 questions: 0 fabricated citations, 5/5 unanswerable → not found, 10/10 answerable answered with the expected source cited, no `<think>` leaked.

## Phase 5: Template intelligence (Stages 1–2)

- **Entry:** Phase 4 done.
- **Deliverables:**
  - `templates/anchors_{pptx,docx,xlsx}.py`, `templates/ir_builder.py` (LLM + validator), `templates/schemas.py`;
  - the `extract_template` job;
  - template endpoints;
  - fixture templates are built in code by `tests/fixtures/templates/__init__.py` (pptx with tables, docx with header/footer + content controls, xlsx with formulas), with golden AnchorMaps in `tests/fixtures/templates/*.anchors.json` (no binary fixtures are committed).
- **Exit:**
  - Golden Anchor Map tests per fixture;
  - validator rejects unknown/duplicate anchors and invalid `write_mode`;
  - an IR built for each fixture passes the validator.
- **Checkpoints:** `/ponytail-audit` (whole repo).
- **Status:** Complete (2026-11-19). Gate: `uv run ruff check .` all checks passed; `uv run ruff format --check .` 117 files already formatted; `uv run alembic check` no new upgrade operations; `uv run pytest` 535 passed (Phases 1-5).
  - Live smoke: qwen3:14b built a valid TemplateIR for the pptx/docx/xlsx fixtures (19-60 s per template).
  - Known limits:
    - IR prompt holds the whole AnchorMap (MAX_ANCHORS=400; large templates may not fit LLM_NUM_CTX=8192);
    - a failed `extract_template` leaves the document `role=template` with points purged (recover by POSTing again);
    - docx skips nested tables, first-page/even headers, and content controls in headers/footers;
    - duplicate content-control tags keep the first;
    - xlsx path context scans at most 100 cells;
    - template packages capped at 5000 parts, 32 MB per part, 128 MB total;
    - `/ponytail-audit` deferred to after Phase 7 by user decision.

## Phase 6: Mapping engine (Stage 3)

- **Entry:** Phase 5 done.
- **Deliverables:**
  - `mapping/extractor.py`, `mapping/engine.py` (per-field state machine, status resolution, confidence tiers, progress);
  - the `run_mapping` job up to `verifying`;
  - `POST …/mapping-runs`, `GET …/mapping-runs/{run_id}`.
- **Exit:**
  - Unit tests for every status rule (0/1/2+ candidates, merge-equal, typed-value rejection, partial conditions, `llm_error` → missing without failing the run);
  - eval: **0 fabricated citations** on the mapping eval set, the seeded conflict fixture yields `conflict`, and absent fields yield `missing` (≥ 95%).
- **Status:** Complete (2026-11-19). Gate: `uv run ruff check .` all checks passed; `uv run ruff format --check .` 131 files already formatted; `uv run alembic check` no new upgrade operations; `uv run pytest` 690 passed incl. llm evals (Phases 1-6), coverage 97%.
  - Live smoke: real API + worker + qwen3:14b mapped a docx template over 2 sources (4 fields, 18.9 s): populated, typed date, conflict (12000 vs 15000) and missing as expected.
  - Known limits:
    - runs stop at `verifying` (`finished_at` null, job `succeeded`) until Phase 7 renders;
    - a retried run recomputes every field (one LLM call per field again);
    - at most 6 hits per field reach the LLM;
    - paraphrased text is `partial`, never `populated`;
    - `allowed_values`, `max_items`, `required`, `unit`, `date_format` have no mapping rule yet;
    - typed numbers read English formats only; dates ISO or English month names only;
    - live eval: 0 fabricated citations, seeded conflicts 2/2, absent fields 8/8 missing, field accuracy 7/8 present fields (87.5%) (qwen3:14b, 18 fields).

## Phase 7: Surgical writers & artifacts (Stage 4)

- **Entry:** Phase 6 done.
- **Deliverables:**
  - `writers/pptx_writer.py`, `docx_writer.py`, `xlsx_writer.py`, `markers.py`;
  - the `rendering` stage of `run_mapping` and the `render_artifact` job;
  - artifact endpoints + signed download.
- **Exit:**
  - Fidelity tests per format: untouched parts C14N-equal (XLSX: byte-equal zip entries); written runs keep `rPr`/`s` style; markers written for missing/conflict; formula cells untouched; output opens in python-pptx/python-docx/openpyxl;
  - signed URL tests (tamper → 403, expired → 410, unknown `artifact_id` → 404); `GET …/artifacts` on another user's project → 404.
- **Status:** Complete (2026-11-19). Gate: `uv run ruff check .` and `uv run ruff format --check .` clean; `uv run alembic check` clean; `uv run pytest` 861 passed (Phases 1-7).
  - Live smoke: qwen3:14b rendered pptx/docx/xlsx and downloaded them via signed URLs.
- **Known limits:**
  - no row/slide/sheet-row insertion (`table_overflow` warning);
  - dates ISO for text targets (`date_format` ignored) and 1900 date system for xlsx;
  - non-ASCII download names become `_`;
  - `max_items` not enforced;
  - an artifact file can be left unreferenced if the final commit fails on every retry;
  - xlsx IR can propose fields on empty cells next to labels that are themselves labels (Phase 5 neighbour heuristic, seen in the live smoke);
  - content controls around tables, rows or cells are not fields (rows inside a row-level control are not anchored).
- **Phase 5 change** (cause: Phase 7 live smoke lost template labels): the IR validator requires `replace_token` on anchors with tokens for both `replace_text` and `fill_cell` (unless the anchor text is exactly one token).
- **Phase 5 change** (cause: Phase 7 audit, writing such a control deleted the table and produced an unreadable file): docx extractor skips content controls around tables/rows/cells and tables whose rows all sit in a row-level control.
- `NotFound` is not retried by jobs (cause: audit; a deleted row never comes back).

## Phase 8: Open WebUI Pipe & chat orchestration

- **Entry:** Phase 7 done.
- **Deliverables:**
  - `integrations/openwebui/doc_intel_pipe.py`;
  - `POST /v1/pipe/files`, `POST /v1/pipe/chat` (SSE);
  - `chat/router.py`, `chat/summary.py`;
  - template confirmation flow;
  - disable Open WebUI's built-in RAG for the Pipe model during setup: create the model override with capabilities `file_context: false` and `builtin_tools: false` (Phase 2 finding: `BYPASS_EMBEDDING_AND_RETRIEVAL=true` only skips embedding, still injects file text, and is persisted config that later env changes don't override);
  - Pipe skips task calls via `__metadata__["task"]` first; the `### Task:` prefix check is safe only while file context is off (Open WebUI's RAG template also starts with `### Task:`).
- **Exit:**
  - Pipe unit tests (task-call skip, SSE → event_emitter mapping, file upload once per file);
  - API tests for the SSE event sequence;
  - manual end-to-end in Open WebUI recorded in the PR: upload 3 sources + 1 pptx, "fill the template" → summary + working download link.
- **Status:** Complete (2026-11-20). Gate: `uv run ruff check .` and `uv run ruff format --check .` clean; `uv run alembic check` clean; `uv run pytest` 1034 passed (Phases 1-8). Manual end-to-end in Open WebUI v0.13.4 (no PR, recorded here): 1 source (4-page PDF) + 1 ten-slide pptx, not the 3 sources the exit item names; "fill the template" → extract (10 slide batches), map 46 populated / 1 partial / 18 missing / 0 conflict, rendered with 0 warnings, downloaded deck opens cleanly. Live testing drove: per-slide IR batches with an anchor and size cap, Ollama `num_predict`, multi-token `replace_token` anchors, `(shape_id, kind)` pptx keys, skipped decorative shapes, shape `pos`, stricter answer and filename escaping.

## Phase 9: Template library

Inserted after Phase 8 (cause: users should be able to generate a deck or document from source files alone, without uploading a template each time). Edits and hardening moved to Phases 10 and 11 (now 11 and 12, after Phase 10 was inserted).

- **Entry:** Phase 8 done.
- **Deliverables:**
  - `library_templates` table (migration `0002_library_templates`) and `library/{id}/original.{ext}` storage;
  - `templates/library.py`: `register` (anchor map + IR built once, at registration) and `adopt` (copy-on-use into the caller's project);
  - CLI `uv run python -m doc_intel.cli seed-template | list-templates | show-template | remove-template`;
  - chat selection: router `format` field, `chat/library.py` (`library_choice`), `render_library`, library path in `POST /v1/pipe/chat`.
- **Exit:**
  - Tests: registration stores file + cached IR and rejects duplicates before any LLM call; adopting copies into the caller's tenant with no LLM call and no `extract_template` job; a second adopt reuses the copy; another user's ids return 404; removing a library template leaves earlier runs and artifacts intact;
  - chat: numbered library list, number and name selection, single format match runs directly, uploaded templates keep precedence, a source DOCX is not auto-confirmed for "make a powerpoint", names and descriptions escaped with `md()`;
  - manual: seed a pptx, attach only a source PDF/DOCX in Open WebUI, "make a powerpoint out of this" → summary + working download link.
- **Phase 5 change** (cause: seeding a second real deck failed `ir_invalid` twice on a table drawn with `shape_text` boxes): `ir_builder` drops three safe model slips before validation (`fill_table_rows` on a non-table anchor, `replace_token` on a static 0-token label, exact `(anchor_id, write_mode, token)` duplicates); the prompt says shape-drawn tables are separate `shape_text` fields.
- **Status:** Complete (2026-11-21). Gate: `uv run ruff check .` all checks passed; `uv run ruff format --check .` 165 files already formatted; `uv run alembic check` no new upgrade operations; `uv run pytest` 1086 passed (Phases 1-9). Manual end-to-end in Open WebUI: two pptx templates seeded with the CLI (the second needed the Phase 5 change above); a new chat with only a source PDF, "make a powerpoint out of this" → numbered library list, the pick ran `run_mapping` on the cached IR with no `extract_template` job and returned a working download. Known gap: some `[...]` tokens stayed unreplaced in that deck; diagnosed separately.

## Phase 10: Universal mapping fixes

Inserted after Phase 9 (cause: Phase 9's known gap. A finance deck mapped against a Spanish-language bank statement left 79 `[MISSING: …]` and 27 `[CONFLICT: …]` markers, 46 of the missing ones typed fields that failed verification). Edits and hardening moved to Phases 11 and 12. Raw `[...]` template tokens were not the cause: the rendered deck had none, and `replace_token` already merged tokens split across runs.

- **Entry:** Phase 9 done.
- **Deliverables:**
  - `mapping/verifier.py`: European numbers when unambiguous (`1.829.914,84`, `444.132,10`, `10,50`); English and Spanish month-name dates (`30 junio 2022`, `1 de junio de 2022`, `30 jun. 2022`, `June 30 2022`);
  - `jobs/handlers.py` `map_run`: `replace_token` fields that share `(token, expected_type, label)` are mapped once per run and share the result (one retrieval and LLM call, the same value on every slide);
  - pptx regression test for a token split across three runs.
- **Exit:**
  - Tests: European and US numbers canonicalize to the same value, ambiguous single-group forms keep the US reading; Spanish and English dates match ISO values, impossible dates and lookalike month words are rejected; repeated tokens cost one `map_field` call, a different `expected_type` or label is not shared; a 3-run split token renders with no leftover token;
  - [x] manual: re-seed the finance deck, map it against the Spanish statement in Open WebUI, and record the populated / missing / conflict counts here.
- **Status:** Complete (2026-11-21). Automated gate passed (2026-11-21): `uv run ruff check .` all checks passed; `uv run ruff format --check .` 165 files already formatted; `uv run alembic check` no new upgrade operations; `uv run pytest` 1117 passed (Phases 1-10).
  - Live test passed (2026-11-21, Open WebUI): a finance pptx template mapped against a Spanish PDF source. Spanish dates and European currency verified, the first slide's KPIs and dates populated, and a token repeated on all 8 slides (the reporting period) has the same value on each. Populated / missing / conflict counts were not recorded.

## Phase 11: Conversational edits & run versioning

- **Entry:** Phase 10 done.
- **Deliverables:**
  - `chat/edits.py`;
  - `POST …/mapping-runs/{run_id}/edits`;
  - router `edit` intent;
  - new run + artifact per edit.
- **Exit:**
  - Tests: every `EditOp` and its validation errors (422, nothing applied); parent run unchanged; version increments; `choose_candidate` only on `conflict`;
  - end-to-end chat edit produces v2 artifact.
- **Status:** Complete (2026-11-21). Automated gate passed (2026-11-21): `uv run ruff check .` all checks passed; `uv run ruff format --check .` 170 files already formatted; `uv run alembic check` no new upgrade operations; `uv run pytest` 1178 passed (Phases 1-11). Covered: `chat/edits.py` (`apply_edits`, `parse_edits`, prompt `edits.md`), `POST …/mapping-runs/{run_id}/edits` (`start_edit_run`), router `edit` intent, Pipe edit turn (`render_artifact` → `_v2` artifact), repeated-token siblings share an edit, chat `set_value` must quote the user's words (ADR-013). No migration (the columns existed since Phase 1).
  - [x] manual: in Open WebUI, after a filled deck, "set <field> to <value>" → v2 download with the value; "use the first value for <conflict field>" → v3; "clear <field>" → missing marker; a value not written in the message is refused; the v1 link still downloads.
  - Live test passed (2026-11-21, Open WebUI): "change bank name to <name>" produced a `_v3` pptx with only that field changed and every other field kept.

## Phase 12: Hardening, evaluation & audit

- **Entry:** Phase 11 done.
- **Deliverables:**
  - full eval suite + report;
  - RAM and latency measurements against [architecture.md § 6](architecture.md#6-memory-budget-24-gb-unified-memory) and NFR-3;
  - confidence tier calibration;
  - log-redaction test across all handlers;
  - security review;
  - README quick-start verified on a clean checkout.
- **Exit:**
  - All test suites green, coverage ≥ 80%;
  - eval hard gates pass (0 fabricated citations, 100% citation verification);
  - measured numbers recorded in `docs/architecture.md`.
- **Checkpoints:** `/ponytail-audit` (whole repo).
- **Status:** Complete (2026-11-21). Automated gate passed (2026-11-21): `uv run ruff check .` all checks passed; `uv run ruff format --check .` 172 files already formatted; `uv run alembic check` no new upgrade operations; `uv run pytest --cov=src/doc_intel` 1196 passed, 1 deselected (`perf`), coverage 98%.
  - Eval (hard gates pass): Q&A and mapping 0 fabricated citations, 100% citation verification; unanswerable 100% "not found"; absent fields 100% `missing`; seeded conflicts 5 of 5; field accuracy 95.5%; source recall@8 100% ([testing-strategy.md § 5](testing-strategy.md#5-rag--mapping-evaluation-testseval-marker-llm)).
  - NFR-3 and RAM measured and recorded in [architecture.md § 6](architecture.md#6-memory-budget-24-gb-unified-memory): 50-page ingest 23.7 s, Q&A max 13.5 s, 30 fields over 5 sources 250.6 s; all targets met.
  - Confidence tiers calibrated on the eval set (0.9: 12/12 correct, 0.8: 9/9), kept unchanged ([system-design.md § 6](system-design.md#6-fieldmappingresult)).
  - `tests/security/test_log_redaction.py`: a sentinel in documents, filenames, labels, chat, LLM replies and edit values never reaches structlog, stdlib logs or stdout across every job handler, chat intent and error path.
  - Security review (no critical/high): fixed escaping of code fences, `~`, newlines and bare URLs (backend `md()`/`_answer_md` and the Pipe); edit replies list every applied op; optional `QDRANT_API_KEY`; Docling `MAX_PAGES = 1000`; 32 MB cap per OOXML XML part on upload; chat questions capped at 2,000 chars; `--no-access-log` in the run command (signed download URLs no longer in access logs). Left as known: uploads spooled before auth (existing shortcut), `/v1/health` does not flag a remote embedding/LLM URL, router auto-confirms the only template-capable document (existing shortcut), `/docs` served without auth.
  - `/ponytail-audit`: no must-fix; fixed 1-based conflict candidate numbers in chat, tenant test for `latest_completed_mapping_run`, size caps on edit ops.
  - README quick start verified on a clean clone of `phase-11-conversational-edits`: `uv sync`, `alembic upgrade head`, `uvicorn`, `/v1/health` all `ok`.
  - [x] manual: live Open WebUI pass (see Phase 10 and 11 manual items), plus: a source whose text contains a ```html fence and a `https://` URL renders as plain text in a Q&A answer; optionally set `QDRANT_API_KEY` in `.env`, `docker compose up -d`, restart the API, and confirm `/v1/health` and a Q&A still work.
  - Live test passed (2026-11-21): the Phase 10 and 11 Open WebUI passes above.

---

## Phase 13: Universal accuracy: number formatting & cross-slide facts

The first two gaps of the [next priority](#next-priority-universal-extraction--mapping-accuracy) list (cause: the Phase 10-12 live finance deck showed raw floats such as `444132.1` and one fact with different values on different slides).

- **Entry:** Phase 12 done (`main` at `0b91610`).
- **Deliverables:**
  - `mapping/verifier.py` `source_text`; `writers/markers.py`: typed values on text targets are written as the verified source span (separators, decimals, sign, magnitude word or glued suffix such as `M`/`bn`/`K`, currency symbol or code, `%`, date as written); xlsx keeps real numbers and serials;
  - `writers/runs.py` `replace_token`: a typed value's marker already shown next to the token is not doubled;
  - `mapping/engine.py` `share_key`: `(fact name, expected_type)`, a named placeholder's inner text or else the label; `shared_facts` shares a key only across slides/sheets/docx sections, never between slots repeated in one ([system-design.md § 7](system-design.md#7-mapping-engine-stage-3)); `map_run` and edits share by it.
- **Exit:**
  - Tests, each on two or more unrelated domains (finance and HR/procurement/operations): source spans for European/US numbers, currency symbols and codes, percent, negatives, magnitude words and dates; fallback for values without evidence; no doubled marker next to a token; a named placeholder with different labels costs one `map_field` call and gets one value; slots repeated on one slide, sheet or docx section are each mapped and edited on their own; generic blanks with different labels and a different `expected_type` are not shared; an edit reaches every sibling;
  - eval hard gates still pass (0 fabricated citations, 100% citation verification), before/after recorded;
  - `uv run ruff check .`, `uv run ruff format --check .`, `uv run alembic check`, `uv run pytest` green.
- **Live-test fixes** (cause: the procurement deck rendered `AED 182.4` for `AED 182.4M` and `91` for `91%`, and three risk cards on one slide got one `[Risk]` value): glued suffixes kept in the source span; same-unit slots never shared.
- **Status:** Complete (2026-11-22). Gate: `uv run ruff check .` all checks passed; `uv run ruff format --check .` 172 files already formatted; `uv run alembic check` no new upgrade operations; `uv run pytest` 1281 passed, 1 deselected (`perf`). Mapping eval before / after: 0 / 0 fabricated citations, 100% / 100% citation verification, seeded conflicts 100% / 100%, absent fields `missing` 100% / 100%, field accuracy 95.5% / 95.5% (the eval calls `map_field` per field, so it does not exercise sharing or display). `/ponytail-review`: one fix, a glued suffix is trimmed only before a whole word (`AED [Spend] Managed` kept `182.4M`); `/ecc:quality-gate` clean. Live re-test on the procurement deck: `AED 182.4M`, `AED 11.6M`, `91%`, `AED 21.5M` as in the source, and the risk cards on one slide each got their own value.

---

## Phase 14: Spatial / card context & 32k retrieval budget

Cause: repeated cards on one slide (`[Wait time]` under three headings) were mapped from the label alone and returned every card's value as a conflict, and with `LLM_NUM_CTX=32768` (since `58d5261`) the extractor still saw at most 6 chunks sized for 8k.

- **Entry:** Phase 13 done (`main` at `58d5261`).
- **Deliverables:**
  - `Anchor.context` / `IRField.context` ([system-design.md § 4-5](system-design.md#4-anchormap)): the static heading, row label or column header next to a slot, found by code (pptx geometry, table row/column labels, docx label paragraph), set on every IR field by `build_ir` and hidden from the LLM schema;
  - context in the retrieval query, the extraction spec and `share_key`; extraction prompt rules for context and for the kind of quantity (a count is not money);
  - candidate check (`extractor.check_candidates`, all or nothing, context fields only, with sibling headings);
  - `prompt_tokens(num_ctx) = max(6144, num_ctx // 2)`, `hit_budget` (6 chunks at 8192, 26 at 32768), `Retriever.search(top_n)` (12 ranked hits) and `with_neighbors` (previous chunks first, then next, reading order); `Hit.chunk_index`.
- **Exit:**
  - Tests on two or more unrelated domains (healthcare, agriculture, HR, environment): card headings above/left, gap limit, title never used, groups, table cell labels, docx label paragraphs, context reaches IR/query/spec/share key, sibling-only values are `missing`, conflicts under one heading stay conflicts, budget at 8k/32k, neighbors order and budget;
  - eval hard gates pass, before/after recorded; `uv run ruff check .`, `uv run ruff format --check .`, `uv run alembic check`, `uv run pytest` green.
- **Eval** (`qwen3:14b`, `LLM_NUM_CTX=32768`; the set grew from 39 to 55 fields with two card templates and two long parallel-section reports; "before" is the Phase 13 code on the same 55 fields, without `context`):

  | Metric | Before | After |
  |---|---|---|
  | Fabricated citations | 0 | 0 |
  | Citation verification | 100% | 100% |
  | Seeded conflicts detected | 100% (5/5) | 100% (5/5) |
  | Absent fields `missing` | 75% (12/16) | 100% (16/16) |
  | Field accuracy | 61.8% (21/34) | 100% (34/34) |
  | Latency p50 / max | 5.3 s / 27.4 s | 5.9 s / 16.2 s |

  Q&A eval unchanged: 0 fabricated, 100% verification, unanswerable 100%, recall@8 100%.
- **Trade-offs:** one extra LLM call per context field with candidates; at 32k a field prompt is up to ~16k tokens (more prompt time per field); a template that reuses one token under different headings no longer shares one value. Rejected while measuring: dropping single candidates in the check (it rejected one of two real conflicting values) and checking fields without context by label (it rejected many correct values).
- **Status:** Complete (2026-11-22). Gate: `uv run ruff check .` all checks passed; `uv run ruff format --check .` 174 files already formatted; `uv run alembic check` no new upgrade operations; `uv run pytest` 1362 passed, 1 deselected (`perf`). `/ponytail-review`: ship, no findings (note: templates registered before this phase have IRs without `context` until uploaded again); `/ecc:quality-gate` clean. Live test pending: `main` stays at `58d5261` until it passes.

---

## Phase 15: Row-grouped table extraction

The third gap of the [next priority](#next-priority-universal-extraction--mapping-accuracy) list (cause: grid templates were mapped cell by cell, so each cell's call saw every record and returned a conflict, nothing, or a value from another record).

- **Entry:** Phase 14 done (branch `phase-14-context-and-retrieval`, `8fe3471`).
- **Deliverables:** `engine.row_groups` (numbered slot grids, native cell grids, `fill_table_rows`), `map_group` (one retrieval and one `table_rows` call per group, row-by-row verification, a row anchored to one quote), `map_fields` (the run loop moved out of `jobs/handlers.py`; the eval calls it too, so it now exercises shared facts and row groups) ([system-design.md § 7](system-design.md#7-mapping-engine-stage-3)).
- **Exit:**
  - Tests on two or more unrelated domains (lab maintenance, volunteer roster, school trips, port arrivals, crops): grid detection and its refusals (gaps, single column, repeated token, static label column, different units), one call per grid, rows in order, mixed-record rows `partial`, unsupported cells `missing`, fewer records than slots, typed cells, unretrieved quotes rejected, injected chunk text is data, `fill_table_rows` rows kept only when verified, progress order;
  - eval hard gates pass, before/after recorded; `uv run ruff check .`, `uv run ruff format --check .`, `uv run alembic check`, `uv run pytest` green.
- **Eval** (`qwen3:14b`, `LLM_NUM_CTX=32768`; 75 fields: a numbered slot grid, a native cell grid and two `fill_table_rows` tables added; before = Phase 14 code):

  | Metric | Before | After |
  |---|---|---|
  | Fabricated citations | 0 | 0 |
  | Citation verification | 100% | 100% |
  | Seeded conflicts detected | 100% (5/5) | 100% (5/5) |
  | Absent fields `missing` | 100% (16/16) | 100% (16/16) |
  | Field accuracy | 72.2% (39/54) | 94.4% (51/54) |
  | Latency p50 / max | 5.6 s / 16.2 s | 5.0 s / 14.5 s |

  The 3 misses are one roster row: the source says "drove the delivery van" and the model wrote "Driver", which is not verbatim, so that cell is `missing` and its two row-mates `partial` (right values, row not anchored). The `fill_table_rows` tables were already right before and stay right.
- **Trade-offs:** grid rows follow source order, so a slot grid whose numbering means something else than "first, second, third record" (for example `[Q1] [Q2]` quarters with two columns) is filled in record order; a cell grid with a static label column is never grouped; two sources that state one record differently give two rows, not a conflict.
- **Status:** Complete (2026-11-22). Gate: `uv run ruff check .` all checks passed; `uv run ruff format --check .` 176 files already formatted; `uv run alembic check` no new upgrade operations; `uv run pytest` 1407 passed, 1 deselected (`perf`). One earlier full run failed once on a seeded conflict that got zero retrieval hits (`no_relevant_chunks`, not a model answer); the field alone and the re-run were correct (`shortcut: not reproduced; investigate Qdrant/embedding under the full suite if it recurs`). `/ponytail-review`: one fix, chat edits shared grid cells across two grids on different slides while mapping did not; `shared_facts` now leaves row-group fields out for both (test added). `/ecc:quality-gate` clean. Live test pending.

---

## Phase 16: Grounded synthesis for summary & finding fields

The fourth gap of the [next priority](#next-priority-universal-extraction--mapping-accuracy) list (cause: `paragraphs`/`bullet_list` summary fields ended `partial`, `missing`, or, measured in this phase, a fake `conflict` of one candidate per source paragraph; verbatim lists overflowed their slot).

- **Entry:** Phase 15 done (branch `phase-15-row-grouped-tables`, `98515e9`).
- **Deliverables:** `extractor.synthesize` (one call, one corrective retry when the reply overflows `max_items`/`max_chars`), `verifier.supported` (exact canonical numbers, >= 60% content words, <= 400 chars per item), `engine._synthesized` (structural trigger, all-or-fallback replacement, confidence `0.7`), `Evidence.item` (per-sentence citations), the chat summary line, and the list one-candidate extraction rule ([system-design.md § 7](system-design.md#7-mapping-engine-stage-3) step 5).
- **Exit:**
  - Tests on two or more unrelated domains (museum survey, warehouse incident; Spanish and German text for `supported`): trigger and its refusals (not found, no chunks, LLM error, conflict, fitting verbatim, other types), unbacked items dropped, unretrieved quotes rejected, `1.8` never backed by `18`, injection text is data, overflow retry, verbatim value replaced only by a complete fitting synthesis, `Evidence.item` round-trips, old runs without it validate;
  - eval hard gates pass, before/after recorded; `uv run ruff check .`, `uv run ruff format --check .`, `uv run alembic check`, `uv run pytest` green.
- **Eval** (`qwen3:14b`, `LLM_NUM_CTX=32768`; 85 fields: summary and findings fields in museum, app beta, warehouse and Spanish library sources added; before = Phase 15 code: the full 81-field run plus a probe of the 4 fields added after it):

  | Metric | Before | After |
  |---|---|---|
  | Fabricated citations | 0 | 0 |
  | Citation verification | 100% | 100% |
  | Seeded conflicts detected | 100% (5/5) | 100% (5/5) |
  | Absent fields `missing` | 100% | 100% (19/19) |
  | Field accuracy | 93.3% (56/60) | 95.0% (57/60) |
  | Values over `max_chars`/`max_items` | not measured (metric added here) | 3 |
  | Synthesized values in the run | n/a | 0 |

  The accuracy gain is the one-candidate rule: the one-sentence incident summary was a fake conflict and is now `populated`. The 3 overflows are verbatim but correct values (museum summary, incident summary, Spanish findings), kept because the synthesis did not pass the bar in this run: one paraphrase item had 56% word support, one retry was still 20 characters over, and the third varied by run (probes on the same input gave a fitting, fully backed 150-character summary in one run and the verbatim fallback in another). Q&A eval unchanged.
- **Trade-offs:** synthesized values are `populated` at confidence `0.7` only when every item passes `supported`; the word check is a sanity filter (an item can still add a few unbacked words), the hard guarantees are verified quotes and exact numbers. A field with limits can cost up to 4 LLM calls. Synthesis is not deterministic on `qwen3:14b`; when it fails the verbatim value stays (never a worse value). For `paragraphs`/`bullet_list`, items from different chunks are now one candidate, so a list conflict needs chunks that contradict each other about the same item.
- **Status:** Complete (2026-11-22). Gate: `uv run ruff check .` all checks passed; `uv run ruff format --check .` 178 files already formatted; `uv run alembic check` no new upgrade operations; `uv run pytest` 1460 passed, 1 deselected (`perf`). `/ponytail-review`: before the eval, synthesized numbers were compared with separators stripped (`1.8` matched `18`); fixed to canonical numbers (test added), then ship. `/ecc:quality-gate` clean. Live test pending.

---

## Phase 17: MLX provider, token scanner fix, tile-card & numbered-list grouping

Cause (Phase 14-16 live test on a 9-slide deck): `[# 1]`..`[# 6]` stage counters were never detected (the bracket token needed a letter) and stayed in the output; repeating KPI, award and risk cards were mapped slot by slot, so sibling slots came back `missing`/`conflict` and award values numbered `[Value 5..7]` fell out of the 1..3 grid; numbered `[Key message 1..3]`, `[Insight 1..3]` lists cost one call per slot and gave duplicate sentences or conflicts; and a faster local LLM server was wanted.

- **Entry:** Phase 16 done and live-tested (`main` at `1a3b6b4`).
- **Deliverables:**
  - `LLM_PROVIDER=openai_compat` (renamed from `openai`): `max_tokens` (same cap as Ollama), `temperature: 0`, `chat_template_kwargs.enable_thinking` (opt-in via `LLM_CHAT_TEMPLATE_KWARGS`, so strict servers never get it), `response_format` json_schema, `<think>` stripping via `complete_json`; `mlx_lm.server` launch command in `.env.example` and development-guidelines § 8 ([DECISIONS.md ADR-005](DECISIONS.md)).
  - Token scanner: `[…]` with any non-space first character and a letter or digit inside (`[# 1]`, `[$ 0.0]`); `[1]` markers and symbol-only units (`Cost [€]`) are not tokens. Own-label context `heading / own label` ([system-design.md § 4](system-design.md#4-anchormap)).
  - `Anchor.card` / `IRField.card` (code-set, hidden from the LLM): repeating cards found by identical container shapes, numbered in reading order.
  - Mapping: tile groups and numbered lists in `row_groups`; one records call per group (`extractor.extract_records`, prompt `slot_records.md`, records keyed by `n`), per-record verification; lists collapse duplicates and fall back to grounded synthesis ([system-design.md § 7](system-design.md#7-mapping-engine-stage-3)).
- **Exit:**
  - Tests on two or more unrelated domains (museum, clinic, garden club, ferry, cycling scheme, choir): provider request shape, think stripping, schema-ignoring server retried; token rules incl. linearity; own label; card detection and refusals; tile and list grouping and refusals; keyed records with skipped `n`; list duplicate collapse; synthesis fallback and its refusals (not after `not_found`, not for typed slots, only when it fills more slots); unretrieved quotes rejected; injected text is data;
  - eval hard gates pass, before/after recorded; `uv run ruff check .`, `uv run ruff format --check .`, `uv run alembic check`, `uv run pytest` green.
- **Eval** (`qwen3:14b`, `LLM_NUM_CTX=32768`; 99 fields: a 3-card station tile group keyed by district, stated in another order in the source, a prose `[Highlight 1..3]` list and an absent `[Sponsor 1..2]` list added; before = Phase 16 code on the same 99 fields, `card` stripped since that code has no tiles):

  | Metric | Before | After |
  |---|---|---|
  | Fabricated citations | 0 | 0 |
  | Citation verification | 100% | 100% |
  | Seeded conflicts detected | 100% | 100% |
  | Absent fields `missing` | 100% | 100% |
  | Field accuracy | 91.7% (66/72) | 95.8% (69/72) |
  | Latency p50 / max | 5.6 s / 29.1 s | 4.1 s / 30.3 s |

  The gain is the highlights list (conflict, conflict, missing before; all three populated and distinct after, verbatim in one records call). The keyed station cards were already right field by field and stay right in one call instead of nine. The 3 misses are the Phase 15 roster row ("drove the delivery van" written as "Driver"), unchanged.
- **Trade-offs:** cards drawn without a container shape are not tiles; a keyed record is tied to its heading by the prompt only (group fields skip the per-field candidate check); synthesized list items are not cut to their own slot's `max_chars`. Templates registered before Phase 17 have no `card` and keep the old grouping until re-registered.
- **Status:** Complete (2026-11-22). Gate: `uv run ruff check .` all checks passed; `uv run ruff format --check .` 181 files already formatted; `uv run alembic check` no new upgrade operations; `uv run pytest` 1556 passed, 1 deselected (`perf`). `/ponytail-review`: symbol-only brackets (`Cost [€]`) had become tokens, fixed to letter-or-digit (test added); `openai_compat` cloud limit documented; synthesized list slots now carry `item = 0` so the chat summary names them. A local scan of the live deck then showed the stage counters still got only the section heading, so the own label is now appended (`Sourcing Pipeline / Requirement`, test added). `/ecc:quality-gate` clean. Live test pending.

---

## Phase 18: Native PPTX chart population & generation

Cause: charts were skipped by the IR prompt, so a template's native chart kept its sample numbers (the live deck's spend chart showed `[Category 1..6]` with values 6..1) and a chart placeholder stayed a token.

- **Entry:** Phase 17 done (branch `phase-17-mlx-and-grouping`, `ee4658f`).
- **Deliverables:** `chart` anchor kind with `ChartRef` (type, series, category count; XY, bubble and seriesless charts skipped), `expected_type` `chart`, write modes `fill_chart` (`chart.replace_data`, styling kept, title tokens unwrapped) and `insert_chart` (native chart at the placeholder's box, type from the data's shape: pie / line / bar / column); IR rules and series columns set by code; `engine._chart_result` (one point per row, kept only when one verified quote states the category and its numbers in order, `_states_point`; at least 2 points or `missing`); empty chart plus marker title for `missing`/`conflict`; chat edits for chart rows ([system-design.md § 4-8](system-design.md#4-anchormap)).
- **Exit:**
  - Tests on two or more unrelated domains (weather station rainfall, library loans by genre, survey shares): scanner ids unchanged by charts, IR validation both ways, point verification (placeholder, non-numeric, duplicate, unanchored, unretrieved, injected, `1.8` vs `18`, swapped pairs in a shared quote, number before its category), `chart_type_for` branches incl. Spanish months and quarters, `replace_data` and `add_chart` outputs reopened with exact values and boxes, markers on both modes, only chart parts change;
  - eval hard gates pass, before/after recorded; `uv run ruff check .`, `uv run ruff format --check .`, `uv run alembic check`, `uv run pytest` green.
- **Eval** (`qwen3:14b`, `LLM_NUM_CTX=32768`; 102 fields: a `fill_chart` rainfall chart stated in prose and a markdown table, an `insert_chart` loans-by-genre chart and an absent wind-speed chart added; before = Phase 17, where `chart` fields could not exist):

  | Metric | Before (Phase 17, 99 fields) | After (102 fields) |
  |---|---|---|
  | Fabricated citations | 0 | 0 |
  | Citation verification | 100% | 100% |
  | Seeded conflicts detected | 100% | 100% |
  | Absent fields `missing` | 100% | 100% (absent chart `missing`) |
  | Field accuracy | 95.8% (69/72) | 95.9% (71/74) |
  | Chart fields correct | not supported | 2/2 populated with exactly the verified points |

  The 3 misses are the Phase 15 roster row, unchanged. An earlier run dropped the table months May and June (`| May | 48 |` is 6 characters after normalization, under the 8-character quote minimum, so the chart was `partial`); the row prompt now asks for such a row to be quoted with its neighbour, and `_states_point` keeps a multi-point quote from backing a swapped pair. Another run in this phase gave `power_outage.estimated_cost` a conflict (an untouched path, `missing` again on re-run): run variance, noted.
- **Trade-offs:** numbers carry no K/M scaling (`$1.2M` is 1.2); a number written before its category is not read as a point (the chart may end `partial`/`missing`, never wrong); the inserted chart type is a rule of thumb on the data's shape; a chart placeholder inside a group gets group child coordinates; docx/xlsx charts are not touched.
- **Status:** Complete (2026-11-22). Gate: `uv run ruff check .` all checks passed; `uv run ruff format --check .` 183 files already formatted; `uv run alembic check` no new upgrade operations; `uv run pytest` 1633 passed, 1 deselected (`perf`). `/ponytail-review`: `markers.content` turned any `fill_table_rows` text value into one-character rows, guard restored (test added); seriesless charts now skipped; the eval finding above led to `_states_point` and the short-row quote rule (tests added). `/ecc:quality-gate` clean. Live test 1 on `mlx_lm.server` (`mlx-community/Qwen3-14B-4bit`) failed `extract_template` with `LLMInvalidOutput` (it ignores `response_format`, so JSON came back fenced or off-schema); fixed on this branch: `openai_compat` appends the schema to the prompt and cuts the JSON object out of fences or prose, and every JSON retry names the failing fields (ADR-005, tests added). Live test 2 on `mlx_lm.server` (charts, Slide 3 key messages, Slide 4 commentary, Slide 9 approvals right) caught three Phase 17 grouping regressions, fixed on this branch (tests on two domains each): keyed cards (distinct static headings) are no longer one records call and map per card again; record cells are anchored per record (re-quoted from the cited chunk's own line; a value shifted in from the next record is dropped); `#` count tokens are typed `number`; `slot_records.md` asks for every record with its own quotes and has an example; a short group logs `group_short`; the IR prompt says an empty native table is always a slot. Live test 3 (`cb2ff2d`) found five more gaps, fixed on this branch with tests on two or more domains each: month-year tokens typed `text`; empty native tables get a code-made `fill_table_rows` field; quote recovery from the cited chunk's lines and its adjacent retrieved chunks (wrong-neighbour citations, table header glued onto rows 2..N); the heading check runs only for slots with sibling headings; `#` count slots need a whole unit-less number stated for their own label and `text` slots one table cell, with one corrective retry; a tile never repeats one value in two slots; the live health test reads `LLM_PROVIDER`. Live test pending.

---

## Next priority: universal extraction & mapping accuracy

Not yet a phase: plan it (entry/exit gates, deliverables) before any code. Found in the Phase 10-12 live tests, where the filled finance deck still shows these gaps.

**Two strict requirements, for every item below:**
1. **Completely universal.** No finance-, language- or template-specific rules, keywords, field names, labels or layouts. Every fix must generalize to any template (pptx/docx/xlsx) and any source document, and is tested on at least two unrelated domains.
2. **Accuracy pushed to the maximum possible**, measured on the eval set ([testing-strategy.md § 5](testing-strategy.md#5-rag--mapping-evaluation-testseval-marker-llm)) before and after each change, without loosening the existing hard gates (0 fabricated citations, 100% citation verification, conflicts never auto-resolved).


## Phase 19: Extraction edge cases, conflict API & custom web UI

Cause (live test of Phases 14-18 on a cash-report deck): bracket tokens in a reconciliation table's cells stayed literal in the output; two side-by-side tables (largest receipts / largest payments) had no heading context of their own, so one could take the other's rows; a credit row appeared in a debits table; a keyed card slot (`Risk:` under `Price inflation`) came back as its own heading. Open WebUI shows conflicts as text only, so a user cannot pick a candidate with its source in one click.

- **Entry:** Phase 18 merged (`main` at `63a821c`).
- **Plan:**
  1. Token cells (`ir_builder`, `runs.fill_rows`): a native table whose every body row is a static label in column 0 plus token cells is a label/value grid, never `fill_table_rows`; every token in a table cell that no field covers gets a code-made `replace_token` field; `fill_rows` clears tokens left in body cells it did not write (marker or fewer rows).
  2. Sibling tables (`anchors_pptx`): table cells carry the nearest heading (`_context`) before the row/column label, so each side-by-side table has its own context, query and prompt.
  3. Direction (`table_rows.md`, `slot_records.md`, extractor specs): row prompts get the sibling headings on the slide and exclude rows that contradict the table's heading or direction; rows the candidate check places under a sibling heading are dropped.
  4. Heading echo (`engine._rule_note`): a text value whose words are all words of its own context is rejected, with one corrective retry; still echoing, it is `missing`.
  5. API: `GET .../mapping-runs/{run_id}/conflicts`, `POST .../mapping-runs/{run_id}/resolve-conflicts` (edit ops under the hood, waits for the render, returns the artifact and the remaining conflicts); `GET/POST/DELETE /v1/library/templates` and `GET /v1/library/scans/{scan_id}` (ADR-014 supersedes the CLI-only part of ADR-012); `pipe/chat` takes an optional `library_template_id` or `template_document_id` that skips routing; CORS for `http://localhost:5173`; `frontend/dist` served at `/` when built.
  6. `frontend/` (React, TypeScript, Vite, Tailwind): chat sessions sidebar with a `+` menu (new chat, Templates), Templates page (drag-and-drop upload, scan status, counts, delete with confirmation), chat workspace (multi-file attachments, template selector, live progress, download card, inline conflict cards with candidates and a custom value, "Apply & Re-render PPTX").
- **Exit:** tests on two or more unrelated domains for each of fixes 1-4 (no domain or template hardcoding); API tests incl. tenant isolation (`404`) on the new run-scoped routes; `uv run ruff check .`, `uv run ruff format --check .`, `uv run alembic check`, `uv run pytest -m "not slow"`, `npm run build` in `frontend/` green; `/ponytail-review`, `/ecc:quality-gate`.
  7. Live-test fixes (procurement and finance decks on `mlx_lm.server`): `_repair` swaps a bracket-less `replace_token` token for the anchor's own token when exactly one matches (procurement failed `ir_invalid` at slide 6); the pptx writer shrinks text that overflows its box with `normAutofit fontScale`; text slots of one box that got the same value get one comparative role check (`slot_roles.md`), and a role the source never states becomes `missing` (finance "Bank / institution" got the account holder's name). See [system-design.md](system-design.md) § 5, § 7 and § 8.
  8. Live-test fixes (procurement deck, run `e9f05471`, 85 populated / 27 partial / 7 missing, 12.5 min): a `fill_cell` cell typed as a number that states a word with no digit is verified as verbatim text (5 supplier ratings were missing and made 25 correct cells partial); a card's text slot that only restates its tile's number is `missing`, and `slot_records.md` asks for the measure's name (4 KPI captions repeated their values); picture tokens (`[Company Logo 1]`, `[Image 2]`) are dropped from the IR, `IR_BUILDER_VERSION` 2; a `#` count quoted as a table row reads its label from that table's header row in the same chunk (6 counts were each remapped alone, 6 retrievals and 12 calls). `LLM_HYBRID_THINKING=false` measured lossless on 70 fields.
  9. Fast-first, think on escalation (`THINK_ON_ESCALATION`, `THINK_ESCALATION_MAX_TOKENS`, `THINK_ESCALATION_SCORE_THRESHOLD`): every first pass stays `think=False`; a conflict, a verification failure or a high-score miss gets one bounded thinking `extract` (budget on top of the reply cap, Ollama and `openai_compat`), `populated`/`partial` never do, a `missing` or failed retry keeps the first result. Tables, charts and record groups escalate once per group (also for an empty group or a column empty in every row), kept only if they fill more cells; an escalated list is re-checked against its length limits. See [system-design.md](system-design.md) § 7.
  10. Finance statements (cause: a MXN bank-statement deck took ~23 min with 34 missing / 25 partial, mostly `verification_failed` and `high_score_miss`, on ~4.5k-token prompts): locale-aware quote numbers (one thousands group read both ways, `DR`/`CR` tags and a trailing minus either sign) and dates (upper-case Spanish, `31/MAR/2025`, `31-mar-25`, unambiguous numeric `31/03/2025`); `IRField.mode` `extractive` | `synthesis` set by the IR model, a synthesis text/list slot written by grounded synthesis without a verbatim pass and never escalated on a high-score miss, a synthesis number derived as the sum or difference of two quoted figures and always `partial`; the context budget is claimed by a batch's opening chunks, then scored hits, then 0.0-score neighbor chunks (`RETRIEVAL_CONTEXT_TOKENS` stays 4500: at 3072 the mapping eval lost a seeded conflict); a synthesis slot gets no heading check and keeps an item worded unlike its quotes when every number it states is quoted, as `partial`; `IRField.mode` is required in the IR model's reply schema (`BatchReply`).
- **Status:** Complete (2026-11-26, closed by the user). Items 1-9 are on branch `phase19`; item 10 continued as [Phase 20](#phase-20-finance-statement-accuracy-locale-verifier-synthesis-mode-context-pruning). Last recorded gate: `ruff check .`, `ruff format --check .` and unit tests green; the full eval failed only `absent_missing` 0.91 < 0.95 (model false positives that predate this work, accepted by the user). The full `pytest` and `npm run build` were not re-run after the last fixes.

**Gaps** (the first two are done in [Phase 13](#phase-13-universal-accuracy-number-formatting--cross-slide-facts); card context and the 32k budget in [Phase 14](#phase-14-spatial--card-context--32k-retrieval-budget); row-grouped tables in [Phase 15](#phase-15-row-grouped-table-extraction); grounded synthesis in [Phase 16](#phase-16-grounded-synthesis-for-summary--finding-fields)):
- **Clean currency and number formatting.** Typed values are written as their canonical form (for example a bare float), not formatted the way the template or source shows them (thousands separators, decimals, currency symbol or code, percent sign). The written text must follow the template's own example or the source's format; xlsx cells keep real numbers.
- **Consistent cross-slide values.** Only fields that share one `replace_token` key share a value. Fields with different tokens or anchors that ask for the same fact (the same label and type on several slides) can still get different values or statuses.
- **Accurate row-grouped tables.** `fill_table_rows` rows must each come from one record in the source, with cells from the same row or entity, never mixed across records. Row order and count follow the source.
- **Grounded synthesis for summary and finding fields.** `paragraphs` and `bullet_list` fields that need a short summary (findings, conclusions, highlights) end up `missing` or `partial` because no single quote matches. They may be synthesized only if every sentence or bullet is backed by verified quotes, with citations kept per sentence; anything not backed stays out.

## Phase 20: Finance-statement accuracy (locale verifier, synthesis mode, context pruning)

Cause: Phase 19 item 10 (a MXN bank-statement deck, ~23 min, 34 missing / 25 partial), carried on branch `phase20` (commit `014d819`).

- **Entry:** Phase 19 items 1-9 on `phase19`.
- **Plan:** Phase 19 item 10 (locale-aware verifier, `IRField.mode`, grounded synthesis path, derived sum/difference figures as `partial`, curate budget tiers, `IR_BUILDER_VERSION` 3).
- **Status:** Complete (2026-11-26, closed by the user). Last recorded gate: as for Phase 19 (full eval `absent_missing` 0.91 < 0.95 accepted; full `pytest` not re-run after the last fixes). Live finance run after it: 64 populated / 37 partial / 15 missing of 116. An audit of that run found the gaps that Phase 21 closes.

## Phase 21: Zero-Fabrication Slot Guards, Token Coverage, and Verifier Diagnostics

Cause (audit of the Phase 20 live runs on the finance and procurement decks): NET MOVEMENT was `populated` with the closing balance, because typed values are verified only as "the number is in a quote", and the one-value-two-roles check covered only `text` slots in one text box. The grid copies of `[Opening Balance]`, `[Net Cash Movement]` and `[Closing Balance]` (text boxes, not a native table) and procurement's `[Scoring method / thresholds]` got no IR field, because the code-made token fields covered only native table cells. Verification failures were retried blind (no reason given, none logged). Free-text slots the IR model marked `extractive` (Key Findings 1-4) had only a verbatim lookup.

- **Entry:** Phase 20 complete (`phase20` at `014d819`).
- **Plan:**
  1. One value, two roles, typed (`engine._check_slot_roles`): `number`/`currency`/`percent`/`date` slots of one slide, sheet or section with different labels that got the same value get the comparative role check (`check_roles`), as `text` slots of one box already do; a role the source does not state is `missing`. A value both roles really hold stays when the check keeps both.
  2. Token coverage for every anchor kind (`ir_builder._token_cells`): every token that no field covers gets a code-made `replace_token` field, not only native table cells (outside a table cell only a named token `{{x}}` / `[x]` / `<x>`: a bare `TBD` or `____` in prose may be the author's text); a token another field already covers in the same unit copies that field's label, description, type and mode. `IR_BUILDER_VERSION` 4; library IRs rebuilt.
  3. Verifier reasons in the retry (`engine._rejection`, `_escalated`): each rejected candidate's reason (`quote_not_in_chunk`, `number_not_in_quote`, `date_not_in_quote`, `slot_rule` with its rule note, `value_unusable`) goes back to the thinking retry through `extract(retry=...)`, over the cited chunks and their neighbors (`_near_cited`); reason codes are logged as `verification_rejected` (codes only, never text). A slot the role check rejects (item 1) gets one `map_field` retry told `slot_role: <value> is the value of <kept role>` (`engine._retry_roles`); the kept role is never dropped.
  4. Synthesis fallback for free-text slots: an `extractive` `text`/list slot that the model reports not found, with a slot large enough for prose (`engine._prose`: `fit_chars`, else `max_chars`, >= 40), gets one grounded synthesis attempt (`_synthesized`; numbered lists such as Key Findings 01-04 through `_list_results`), at most `partial` when weakly backed (`_backing`). Typed, short and unsized slots stay strict `not_found`.
- **Exit:** tests on two or more unrelated domains for each item; `uv run ruff check .`, `uv run ruff format --check .`, `uv run alembic check`, `uv run pytest` green; live re-run of both decks; `/ponytail-review`, `/ecc:quality-gate`.
- **Later phases** (from the same audit, in order): 5. a regression benchmark (`tests/eval/bench/`: gold values for real-shaped decks, populated-but-wrong rate, row alignment, multilingual cases); 6. Docling tables: collapse spanned cells (`data.grid` repeats them), join a table split across consecutive pages; 7. row and block provenance ids (`[P1-T2-R04]`) with structured rows in the chunk payload, each cell verified against its cited row; 8. a `derived` field mode, aggregates computed in Python over parsed table rows (needs 7 and an ADR).
- **Status:** Complete (2026-11-26). Live re-run of both decks (backend restarted on the Phase 21 code): procurement slide 5 `[Scoring method / thresholds]` and finance slide 8 Key Findings 01–04 and the slide 7 chart summary populated. `/ponytail-review` over `15f7263^..HEAD`: no tenant, citation or logging violation; fixed: a weak synthesized list item no longer replaces a verbatim `populated` slot (`_list_results`, new test in `test_prose_fallback.py`), and `_retry_roles` overwrites only `rag` shared copies; `_token_cells` covering instruction-style text-box tokens is left as a `# shortcut:`. `/ecc:quality-gate` (ruff check and format per changed file) clean. Final gate: `uv run ruff check .` all checks passed; `uv run ruff format --check .` 204 files already formatted; `uv run alembic check` no new upgrade operations; `uv run pytest tests/unit tests/integration tests/security` 2152 passed (eval not re-run after the review fixes; last full run as below).
  Known limits from the live finance run, carried to later phases (no clean general guard without an extra LLM call per typed slot): an extractive typed slot accepts a number that sits in its quote under another label (`NET MOVEMENT` took the closing balance from the header block; the reconciliation `Closing balance` took a "balance brought forward" row), because the slot-role check runs only when two slots on a slide share a value under different labels; slide 1 `CLOSING BALANCE`, `TOTAL MONEY IN`, `TOTAL MONEY OUT` went `missing` (`evidence_failed_verification`) in this run but populated in an earlier one, and candidates are not persisted, so the rejection codes are not recoverable. Fix belongs with item 7 (each value verified against its cited row's label).
  Items 3 and 4 done (2026-11-26): `ruff check .` all checks passed; `ruff format --check .` 204 files already formatted; `alembic check` no new upgrade operations; full `pytest` 2152 passed, 1 failed: the eval's `absent_missing` 0.913 < 0.95 (21/23, the Phase 19/20 baseline the user accepted; the engine before items 3 and 4 scores the same 0.913 on this eval, so no regression). Integration fixtures got the prose-sized slots' extra synthesis reply. Remaining: the live re-run of both decks, `/ponytail-review`, `/ecc:quality-gate`.
  Items 1 and 2 done (2026-11-26): `ruff check .` all checks passed; `ruff format --check .` 202 files already formatted; `alembic check` no new upgrade operations; `pytest tests/unit tests/integration tests/security` 2120 passed; library IRs rebuilt at `IR_BUILDER_VERSION` 4 (finance 119 fields, every token covered; procurement 89 fields, only the two logo tokens left uncovered). Remaining: items 3 and 4, the full `pytest` with the eval, the live re-run of both decks, `/ponytail-review`, `/ecc:quality-gate`.

## Phase 22: Regression Benchmark Harness & Docling Table Span/Multi-Page Cleanup

Cause: Phase 21 audit items 5 and 6 (see Phase 21 "Later phases"). The eval had no gold set for real-shaped decks and could not catch a value `populated` under the wrong label (`NET MOVEMENT` taking the closing balance) or a table row mixed across source rows; Docling's `data.grid` repeats a spanned cell's text in every grid position it covers, and a table split across consecutive pages is parsed as separate tables.

- **Entry:** Phase 21 complete (`phase-21-slot-guards` at `bf47bbb`).
- **Plan:**
  1. Regression benchmark (`tests/eval/bench/`): synthetic real-shaped cases (finance statement, procurement review, a multilingual case) with `gold.json`, scoring (a) field accuracy, (b) populated-but-wrong rate (a `populated` value that differs from gold, e.g. a label mismatch), (c) row-alignment accuracy (every cell of a populated template row comes from the same source row).
  2. Docling tables (`ingestion/docling_parser._parse`): collapse spanned/merged cells using the cells' real row/column spans instead of repeating `data.grid` text; join tables with the same header on consecutive pages into one table.
- **Exit:** failing tests first for each item; `uv run ruff check .`, `uv run ruff format --check .`, `uv run alembic check`, `uv run pytest tests/unit tests/integration tests/security` green; `/ponytail-review`, `/ecc:quality-gate`.
- **Later phases:** 7. row and block provenance ids (`[P1-T2-R04]`) with structured rows in the chunk payload, each cell verified against its cited row (Phase 23); 8. a `derived` field mode, aggregates computed in Python over parsed table rows (needs 7 and an ADR; Phase 23).
- **Status:** Complete (2026-11-26). Item 1: `tests/eval/bench/` (`score.py` pure scorer, `gold.json`, cases `finance_statement`, `procurement_review`, `multilingual`; `test_bench.py` live runner, only `fabricated_citations == 0` gated); `matches` and the chunk `ingest` shared with `test_mapping_eval.py`. Live bench baseline (MLX Qwen3-14B): field accuracy 0.905 (19/21), populated-but-wrong 0.0 (0/17), row alignment 1.0 (3 rows, all procurement slot rows; the finance and multilingual transaction tables did not come back `populated`, so no table row was scored live). Item 2: `docling_parser._table_rows` (each cell once at its top-left slot from `table_cells`) and `join_split_tables` (same header row, next page, chains), tests in `tests/unit/test_docling_tables.py` with real docling_core classes; not checked on a real multi-page PDF. `/ponytail-review`: fixed a gold `partial` with a matching value counted as populated-but-wrong, and the duplicated ingest block. `/ecc:quality-gate` clean on the 6 changed Python files. Gate: `uv run ruff check .` all checks passed; `uv run ruff format --check .` 209 files already formatted; `uv run alembic check` no new upgrade operations; `uv run pytest tests/unit tests/integration tests/security` 2176 passed (full mapping eval not re-run).

## Phase 23: Row & Block Provenance IDs (`[P1-T2-R04]`) & Per-Row Label Verification

Cause: Phase 21 audit item 7 and the Phase 21 known limit: an extractive typed slot accepts a number that sits in its quote under another label (`NET MOVEMENT` took the closing balance from the header block; the reconciliation `Closing balance` took a "balance brought forward" row), because a typed value is verified only as "the number is in a quote". Table cells carry no source-row identity, so a template row can mix cells from different source rows unseen.

- **Entry:** Phase 22 complete (`phase-22-bench-and-tables` at `4f23e90`).
- **Plan:**
  1. Provenance ids: deterministic ids per parsed element, `[P<page>-T<table>-R<row>]` for a table row and `[P<page>-B<block>]` for a text block; table chunks keep their structured rows (`{column header: cell value}` with the row id) in the chunk payload.
  2. Per-row label verification: when a typed value is cited from a labelled table row (or column), the row/column label must match the slot's role; a mismatch (`Balance brought forward` or `Net movement` for a `Closing balance` slot) is rejected with reason code `row_label_mismatch`, which the existing verifier-reason retry sends back so the model can find the true row.
  3. Row alignment: every cell of a template table row (row groups, `fill_table_rows`) must cite the same source row id; a row mixing source rows is rejected.
- **Exit:** failing tests first for each item (unit and integration); `uv run ruff check .`, `uv run ruff format --check .`, `uv run alembic check`, `uv run pytest tests/unit tests/integration tests/security` green; `/ponytail-review`, `/ecc:quality-gate`.
- **Later phases:** 8. a `derived` field mode, aggregates computed in Python over the structured rows (needs an ADR; Phase 24).
- **Status:** Complete (2026-11-26). Item 1: `chunker._provenance` / `_table_rows` give ids in element order (`P<page>-T<n>-R<nn>`, `P<page>-B<nn>`, no `P` segment without pages); payload keys `block_ids` and `rows` (`TableRow{id, cells}`), chunk text unchanged; `Hit` / `_hit` read them optionally (old points: none until re-ingested); `format_hit` shows `[<row id>]` before each table row; `LLMQuote` strips displayed row ids only. Item 2: `engine._row_label_note` in `_rejection` (the real gate): `row_label_mismatch` when the value's cells are labelled otherwise and another cell labelled like the slot states a value of its type; goes to the thinking retry with both row ids (`verifier.states_value`). Item 3: `engine._mixed_rows`: a `fill_table_rows` row whose cells no single source row states is dropped (`row_mixed` logged); in multi-row record groups the best row's cells are kept (`_stray_cells`), keyed cards exempt. Prompts `field_extract`, `slot_values`, `table_rows`, `slot_records` got one line on row ids. `/ponytail-review`: fixed keyed cards losing values from two source rows, `[B12]`-style references stripped from quotes, a text-only labelled row counted as the true row; wrapped Docling continuation rows looking mixed left as a `# shortcut:`. `/ecc:quality-gate` clean on the 14 changed Python files. Gate: `uv run ruff check .` all checks passed; `uv run ruff format --check .` 211 files already formatted; `uv run alembic check` no new upgrade operations; `uv run pytest tests/unit tests/integration tests/security` 2203 passed. Not run: the full mapping eval, the bench, a live re-run of the finance deck (needs a re-ingest for rows); label checks cover table rows only, a text-block header (not parsed as a table) is still unchecked.

## Phase 24: `derived` Field Mode — Deterministic Python Aggregations Over Structured Rows

Cause: Phase 21 audit item 8. Totals, net movements, counts and category breakdowns (`TOTAL MONEY IN`, `TOTAL MONEY OUT`, `NET MOVEMENT`, `CATEGORY BREAKDOWN`) are printed in no source; as `synthesis` slots the LLM did the arithmetic and the result was at best `partial` (ADR-007). Phase 23's structured rows make the computation possible in code. Design: ADR-018.

- **Entry:** Phase 23 complete (`phase-23-row-provenance` at `b5ba8fa`).
- **Plan:**
  1. IR: `FieldMode` gains `derived`; `IRField.derivation` (`Derivation`: `op` in `sum | diff | count | min | max | group_sum`, `column`, `minus`, `where`, `tag`, `group_by`, `top_n`, `exclude_rows`); the IR builder classifies `derived`; `IR_BUILDER_VERSION` 5.
  2. Aggregation engine (`mapping/derived.py`, pure): per-column number convention (European `1.829.914,84 $`, `402.031,45 CR`, `181.223,68 DR`, US), `DR`/`CR` as tags, `Decimal` arithmetic, output rendered in the source convention; fail closed on gaps, ambiguous or unparseable cells, missing columns.
  3. Mapping: `QdrantStore.table_chunks` (tenant-filtered, every table chunk of the run's documents) via `Retriever`; a `derived` slot is mapped alone, bound by the IR `derivation` or one LLM binding call (`LLMDerivation`: table id and exact headers, no numbers), then computed; one `Evidence` per row used with new optional `Evidence.row_id`; `populated`, else `missing`.
  4. End-to-end finance check: the four slots above computed exactly from an ingested statement, zero fabricated citations, `missing` when a required column is absent.
- **Exit:** failing tests first for each item (unit and integration, plus tenant isolation for `table_chunks`); `uv run ruff check .`, `uv run ruff format --check .`, `uv run alembic check`, `uv run pytest tests/unit tests/integration tests/security` green; `/ponytail-review`, `/ecc:quality-gate`.
- **Status:** Complete (2026-11-27). Item 1: `FieldMode` `derived`, `Derivation` (validator: `group_by` iff `group_sum`, `minus` only for `diff`, no `tag` on a `diff` without `minus`), `IR_BUILDER_VERSION` 5. Item 2: `mapping/derived.py` (`tables`, `compute`, `named`, `row_lines`/`row_line`); `Computed.number` carries the exact `Decimal`, stored as int/float, never re-parsed from the rendered text; parentheses negatives, mixed `CR`/`DR` without a `tag`, ambiguous or mixed conventions and row gaps fail closed. Item 3: `QdrantStore.table_chunks`/`Retriever.table_chunks` (tenant-isolation test), engine `_derived` (mapped alone, outside batches and row groups), binding prompt `derive_bind.md` with `LLMDerivation{table, not_found, derivation}`, one `Evidence` per row with `row_id`. Item 4: `tests/integration/test_derived_e2e.py` (European `$` statement and a `CR`/`DR` `Amount` statement, exact hand-computed totals, net and top-3 breakdown, fail-closed missing column). Gate: `uv run ruff check .` clean, `uv run ruff format --check .` 216 files formatted, `uv run alembic check` no new operations, `uv run pytest tests/unit tests/integration tests/security` 2258 passed; `/ponytail-review` findings 1-3 and 5 fixed, 4 left as a shortcut; `/ecc:quality-gate` clean. Follow-up (2026-11-27, cause: the known limits above): summary-row guard (`derived.summary_rows`: a row equal to the running or cumulative sum of at least two earlier values fails closed with `summary_row`; one corrective re-binding naming the row ids; an `exclude_rows` id must itself be a detected summary row, else `exclude_unverified`); writer round trip (`tests/integration/test_derived_pptx.py`, a computed currency renders in the cited rows' convention and affix via `derived.render_like`); bench case `finance_derived` (Spanish headers, European `$` cells, printed TOTAL row), live run on Qwen3-14B: 4/4 fields correct, overall 23/25, populated_but_wrong 0, fabricated_citations 0. Gate: ruff check/format clean, alembic check clean, 2274 passed. Not run: the full mapping eval, a live re-run of the real finance deck (needs a re-ingest). Known limit: the `.md` parser keeps pipe tables as plain text, so Markdown uploads get no `rows` and their derived slots are `missing`.

## Phase 25: Live Finance Deck Fixes — Deck-Wide Role Guard, Amount-in-Identifier Rejection, Ranked Derived Slots

Cause: live run of the finance deck (`finance_test.pdf`) after Phase 24. Slide 2's net movement took the closing balance and the closing balance went `missing`; slide 4's Reference column was filled with amounts; slide 5 (categories) and slide 6 (largest payments and receipts) were `missing` because the IR classified every slot `extractive`. Design: ADR-019.

- **Entry:** Phase 24 complete (`phase-24-derived-aggregations` at `80ee915`).
- **Plan:**
  1. Deck-wide slot-role guard (`engine._check_slot_roles`): typed slots grouped by canonical number across the deck (`"$ 402.031,45"` == `"402.031,45 $"` == `402031.45`), not per slide; dates stay per slide (shortcut).
  2. IR classification (`ir_builder`): net-movement labels (EN/ES) forced to `derived`; numbered ranking or breakdown slot grids (`_ranking_slots`: ranking word plus a number or currency slot in the numbered group) forced to `derived`; `IR_BUILDER_VERSION` 6.
  3. Amount in an identifier column: `verifier.is_amount` and `engine._amount_in_text` reject a pure amount in a text slot, table column or grid cell whose header names an identifier, reference, description or date kind (code `amount_in_text_column`); the group escalation retry receives the notes (`extract_rows`/`extract_records` `notes`).
  4. Ranked derivations: `Derivation` gains `op` `top`, `rank`, `group_sep`, `pick`; `group_sum` with `group_sep` and `rank`; `top` (k-th largest row by magnitude, `tag` CR/DR, the slot takes the `pick` cell); `rank` set by code from the field id's slot number for ranking slots only; `rank_out_of_range`; `_check_ranks` (a record's cells must cite the same rows, two ranks never the same rows, else `missing`, code `rank_mixed`).
- **Exit:** failing tests first for each item; `uv run ruff check .`, `uv run ruff format --check .`, `uv run alembic check`, `uv run pytest tests/unit tests/integration tests/security` green; `/ponytail-review`, `/ecc:quality-gate`.
- **Status:** Complete (2026-11-27). Item 1: typed role groups keyed by canonical number (`canonical_value`), deck-wide. Item 2: `_names_net_movement`, `_names_ranking`, `_ranking_slots`, `SLOT_NUMBER` in `templates/schemas.py`; the `template_ir.md` prompt names ranked and breakdown slots as `derived`; `IR_BUILDER_VERSION` 6 (templates are re-extracted on the next sync). Item 3: `is_amount`, `_amount_in_text`, notes into the escalated group pass; unit tests in `tests/unit/test_amount_in_text.py`. Item 4: `derived._top` and ranked `_groups`, `derive_bind.md` documents `top`, `pick`, `group_sep` and leaves `rank` null, `engine._slot_rank`, `_check_ranks`; unit tests in `test_derived.py`, `test_derived_mapping.py`, `test_ir_builder.py`, `test_mapping_engine.py`, ranked case in `tests/integration/test_derived_e2e.py`. `/ponytail-review` findings fixed: the rank record key used column header context (now the first field id word), rank was applied to any `_2` copy (now only ranking slots), `top` mixed signs on an untagged signed column (`mixed_tags`), ambiguous header words account/card/details/cuenta/tarjeta removed from the identifier list, a dead check removed. Gate: `uv run ruff check .` all checks passed; `uv run ruff format --check .` 218 files already formatted; `uv run alembic check` no new upgrade operations; `uv run pytest tests/unit tests/integration tests/security` 2321 passed; `/ecc:quality-gate` clean on the 12 changed Python files. Not run: a live re-run of the finance deck (needs an IR rebuild at version 6), the live bench, the full mapping eval. Known limits: net-movement, ranking and identifier header word lists are English/Spanish only; dates stay per-slide in the role guard; ranked cells cost one binding LLM call each.

## Phase 26: Derived IR and Role Tuning

Cause: live run of `finance_test.pdf` at `IR_BUILDER_VERSION` 6. TOTAL MONEY IN/OUT, TOTAL DEPOSITS/WITHDRAWALS, NET MOVEMENT and Category 1..5 (amount slots typed text) stayed `extractive`; `slot_role` rejected `total_deposits` and `largest_credit_amount`; LARGEST PAYMENTS did not get DR rows.

- **Entry:** Phase 25 complete (`phase-25-live-finance-fixes` at `ab26dde`).
- **Plan:**
  1. IR classification (`ir_builder`): directional totals, un-numbered largest credit/debit singletons, net movement and category grids forced to `derived`; `IR_BUILDER_VERSION` 7.
  2. `derivation_intent(field) -> (op, tag)` fixes op and tag after binding; fails closed when the tag cannot apply.
  3. Role guard and retrieval: `_check_slot_roles` end-only role key; `_group_query` CR/DR hint.
- **Exit:** failing tests first for each item; `uv run ruff check .`, `uv run ruff format --check .`, `uv run alembic check`, `uv run pytest tests/unit tests/integration tests/security` green; `/ponytail-review`, `/ecc:quality-gate`.
- **Status:** **Complete** (2026-11-27). Item 1: `ir_builder` forces `derived` for directional totals (label or field id; context only for bare labels; count words excluded; non-direction phrases such as credit limit, payment due, income statement stripped), un-numbered largest credit/debit singletons, net movement via context, and category grids with text-typed amounts re-typed currency (needs a category or breakdown word); `IR_BUILDER_VERSION` 7. Item 2: pure `derivation_intent(field) -> (op, tag)` (sum CR, sum DR, diff, top CR|DR, group_sum), fails closed when the tag cannot apply (untagged column without a matching where or header; top on a text slot without `pick`); the binder sees `section_path` and context. Item 3: `_check_slot_roles` compares an end-only, filler-stripped role key (Slide 2 closing vs net guard kept); `_group_query` adds a CR/DR hint so paired LARGEST RECEIPTS / LARGEST PAYMENTS grids query separately. Gate: `uv run ruff check .`, `uv run ruff format --check .`, `uv run alembic check` clean; `uv run pytest tests/unit tests/integration tests/security` 2359 passed; `/ponytail-review` findings 1-9 fixed; `/ecc:quality-gate` clean. Not run: the live finance bench, a template re-extract at version 7. Known limits: EN/ES vocabularies only; Spanish "Fecha valor" role key reads as "Fecha" (shortcut).

## Phase 27: Universal Layout-Aware Parser

Cause: read-only parse inspection of `finance_test.pdf`. Five parser gaps feed the mapping errors: summary label→value pairs are separate text items; a multi-column summary line and its value line are not paired; a banner row 0 names the real columns `col2`…; a table split across pages stays split when a header, footer or carry-forward line sits between the parts; carry-forward and total rows are summed as data (`Fees` + `Total charged` double-counts).

- **Entry:** Phase 26 complete (`phase-26-derived-ir-and-role-tuning` at `b912c5c`).
- **Plan:**
  1. Docs: `region`, `bbox`, `kv` (`label`, `value`), `caption` on `ParsedElement`; `row_role` on `TableRow` (`docs/data-model.md` § Parsed document, `docs/system-design.md` § 2).
  2. `docling_parser`: region classification from Docling bbox / labels; `kv` pairing (adjacent pair, multi-column line pairing by x); banner row → `caption`; `join_split_tables` across header / footer / carry-forward elements.
  3. `chunker`: footers not indexed; `kv` packed as `Label: value` text chunks; `row_role` per `TableRow`; caption as the table chunk heading.
  4. `derived._kept` skips `carry_forward` / `total` rows.
- **Exit:** failing tests first for each item (incl. the 2-row `Fees` + `Total charged` case and the five `finance_test.pdf` structures, on synthetic fixtures); `uv run ruff check .`, `uv run ruff format --check .`, `uv run alembic check`, `uv run pytest tests/unit tests/integration tests/security` green; `/ponytail-review`, `/ecc:quality-gate`.
- **Status:** **Complete** (2026-11-27). Item 1: `ParsedElement` gains `region`, `bbox`, `label`, `value`, `caption` and type `kv`; `TableRow.row_role` (old points read `data`); EN/ES phrase lists in `ingestion/phrases.py` (carry-forward, total, page number). Item 2: `docling_parser` reads top-left bboxes; header / footer only from Docling labels or a page band with a page-number line or digit-stripped repeat on 2+ pages; `pair_kv` pairs adjacent label→value (right with nothing label-like between, or below over a single value), multi-column label/value lines by x-overlap, and a Docling-merged label line only from the conversion's layout cells (fails closed); `strip_banner` takes a banner row 0 (only or spanning Docling cell) as `caption`, a following amount row makes the table headerless; `join_split_tables` joins across footers, running or page-number headers and carry-forward / continuation lines, never across a different caption, a one-off header or an all-empty header. Item 3: chunker skips footers, packs `kv` as `Label: value` text chunks, uses the caption as the table heading, tags `row_role` (`total` only with amount-only siblings). Item 4: `derived._kept` skips non-`data` rows; an `exclude_rows` id of such a row is accepted. `finance_test.pdf` calibration: pages 1–3 table joined (46 data rows, real 5-column header; 4 carry-forward), page-4 `Fees` + `Total charged` headerless with caption (1 data, 1 total), kv `Previous balance`, summary `Deposits & credits`, `Withdrawals & debits`, `New balance`. `/ponytail-review`: 4 must-fix (cross-caption join, one-off header join, dated `TOTAL` merchant tagged total, kv mispairing) and 5 more fixed TDD. Gate: `uv run ruff check .` all checks passed; `uv run ruff format --check .` 219 files already formatted; `uv run alembic check` no new upgrade operations; `uv run pytest tests/unit tests/integration tests/security` 2398 passed; `/ecc:quality-gate` exit 0 on the 9 changed Python files. Not run: re-ingest of `finance_test.pdf` and the live bench (existing points lack `row_role` / `kv` until re-ingest). Known limits: the deposit-guarantee notices on page 4 of `finance_test.pdf` are mid-page body text and stay indexed (no generic rule); bands fixed at 8% (shortcut); a bare 3-capital label (VAT) is not paired; a merged label line is split only when layout cells spell it exactly.

## Phase 28: Generalized Derived Bindings and Role Constraints

Cause: Phase 27 live run on `finance_test.pdf`. `total_deposits` failed with `derived_rejected` `column_missing` while an equivalent total succeeded (the LLM binder's `column` string is matched exactly against the headers, and each slot is bound on its own). Ranked `*_category_N` labels were derived but their paired amounts stayed extractive (the rank word sits only on the label sibling), and `group_by` came only from the LLM. Count, period-date and opening-balance slots took values with the opposite direction or a prior/running role, because no candidate check looked at the label bound to the cited number.

- **Entry:** Phase 27 complete (`phase-27-universal-layout-parser` at `eb3cac8`).
- **Plan:**
  1. `derived.resolve_columns`: named headers resolve by `normalize` equality; the amount column resolves from table structure (numeric data cells, direction-named header, column with both CR and DR cells, single numeric column), the LLM string only as a tie-break among real numeric headers, else `column_ambiguous`. Equivalent slots (same `(op, tag, residual label words)`, no `where`) share one binding per run.
  2. `IR_BUILDER_VERSION` 8: a numbered label/amount pair on one slide inherits ranking from either member. The engine binds one `group_sum` per ranked series; `group_by` resolves structurally (repeating text column, or the single `·` / `:` leading segment), else `group_ambiguous`; `rank_tied` and `rank_out_of_range` fail closed for both cells of a rank.
  3. Role constraints: `verifier.bound_labels` gives the label bound to each cited number; `direction_mismatch` (inflow vs outflow), `temporal_role_mismatch` (period/closing dates vs opening/prior labels), `running_balance_cell` (an opening slot drops unlabelled table-row cells when a labelled opening survives; labelled openings with different values stay a conflict).
- **Exit:** failing tests first on synthetic, domain-agnostic fixtures; `uv run ruff check .`, `uv run ruff format --check .`, `uv run alembic check`, `uv run pytest tests/unit tests/integration tests/security` green; `/ponytail-review`, `/ecc:quality-gate`.
- **Status:** **Complete** (2026-11-27). New tests: `tests/unit/test_role_constraints.py`, `tests/unit/test_derived_resolution.py`, plus additions to `test_ir_builder.py`, `test_derived_mapping.py`, `tests/integration/test_derived_e2e.py`. New codes: `column_ambiguous`, `group_ambiguous`, `rank_tied`, `intent_mismatch`, `direction_mismatch`, `temporal_role_mismatch`, `running_balance_cell` (only `column_missing` maps to `no_relevant_chunks`). `/ponytail-review`: 5 must-fix (coarse shared key, one-sided CR balance column beating a named column, a date-like single numeric column overriding the LLM header, `top`/date slots pulled into a group series, a header-labelled opening dropped as a running cell) and 3 more (cross-slide ranking inheritance, context direction words on non-bare labels, rank-failure re-binding) fixed TDD. Gate: `uv run ruff check .` all checks passed; `uv run ruff format --check .` 221 files already formatted; `uv run alembic check` no new upgrade operations; `uv run pytest tests/unit tests/integration tests/security` 2434 passed; `/ecc:quality-gate` exit 0 on the 9 changed Python files. Not run: template re-sync at IR v8 and the live bench. Known limits: bound labels follow the label-before convention (prose like "N x and M y" can attach the wrong label); opening vocabulary is EN/ES and misses synonyms like "start" / "last" (slot goes missing, never wrong); a currency word inside a cell makes its column non-numeric; groups key on stripped label text without case or accent folding.

## Phase 29: Grounded Notes, Category Fallback and Copy Agreement

Cause: read-only inspection of finance run `4eec905d` (IR `e63affb1`): the Slide 2 notes were `extractive` and went `missing(evidence_failed_verification)` (no chunk states a note verbatim); `category_1..5` failed because the statement has no category column and every description is distinct (`column_ambiguous` / `group_ambiguous`); six `[Reporting Period]` copies were mapped one by one (context differs per slide) and two ended `conflict`; NUMBER OF CREDITS/DEBITS each got the same two unlabelled "N items" lines (`conflict`).

- **Entry:** Phase 28 complete (`phase-28-generalized-derived-and-role-constraints` at `472cf49`).
- **Plan:**
  1. Grounded synthesis for narrative slots: `ir_builder._is_narrative` forces note/comment/observation/insight/finding/recommendation/takeaway text slots (EN/ES, un-numbered) to `synthesis`, reusing `mode` (no second verification field); `engine._paraphrased` gives an `extractive` prose slot still `missing(evidence_failed_verification)` after the thinking retry one grounded synthesis; `field_synthesis.md` allows paraphrased takeaways, every figure still quoted. `IR_BUILDER_VERSION` 9.
  2. Category breakdown: balance columns never summed, ranked or counted; an untagged `group_sum` takes the CR/DR column and tag `DR`; a group column must repeat, share a delimiter or name the group, else the LLM sorts the rows (`row_categories.md`, `Category (assigned)`), always `partial`.
  3. Conflicts: a named period token shares one answer across slides (`share_key`); directional counts are `derived` `count` over the joined table (`ir_builder._is_count`, column from the table structure).
  4. Cover metadata (Prepared For / Prepared By / Date): skipped by decision; no stored template has those slots and missing fields keep the FR-12 marker.
- **Exit:** failing tests first for each item; `uv run ruff check .`, `uv run ruff format --check .`, `uv run alembic check`, `uv run pytest tests/unit tests/integration tests/security` green; `/ponytail-review`, `/ecc:quality-gate`.
- **Status:** **Complete** (2026-11-28). New tests: `tests/unit/test_category_fallback.py`; additions to `test_prose_fallback.py` (paraphrase kept, invented number dropped, a fixed retry stays verbatim), `test_ir_builder.py` (narrative and count forcing, version 9), `test_mapping_engine.py` (period copies), `test_derived_mapping.py` (directional counts). Tests changed for the new behaviour: the "Net movement note" slot now reads `synthesis`; two group-ambiguity tests now script the row sort's reply. `/ponytail-review`: 4 must-fix fixed TDD (a printed category summary re-sorted by the LLM, `[Period total]` copies merging, a count over a balance column, synthesis before the thinking retry turning a misquoted name into prose). Gate: `uv run ruff check .` all checks passed; `uv run ruff format --check .` 223 files already formatted; `uv run alembic check` no new upgrade operations detected; `uv run pytest tests/unit tests/integration tests/security` 2457 passed; `/ecc:quality-gate` exit 0 on the 10 changed Python files. Not run: template re-sync at IR v9 and a live finance re-run, the live bench. Known limits: narrative, period, balance and group-header vocabularies are EN/ES only; an untagged breakdown groups outflows; the row sort is skipped past 150 data rows; summary "N items" lines are not used for counts.

## Phase 30: Table-Query Planner, Universal Slot Types, Feedback Escalation and Context Hygiene

Cause: live finance logs at IR v9: derived slots failed `column_missing` (`total_deposits`) or `column_ambiguous` (`upcoming_awards_contract_category_1`, re-bound once per numbered copy), counts fell back to LLM text extraction; `period_with_highest_outflow` took an amount and was caught only by `slot_role`; `think_escalation` spent up to ~2k think tokens on `verification_failed` / `high_score_miss` with no status change (no feedback, repeated after a `slot_role` retry); 30–50% of prompt chunks scored 0.0 (up to ~4.4k context tokens). Every fix is domain-agnostic: no column alias or department keyword list.

- **Entry:** Phase 29 complete (`phase-29-grounded-notes-and-copy-agreement` at `1a6a5ab`).
- **Plan:**
  1. Table-query planner: the derived binder (`derive_bind.md`, headers + sample rows) plans over universal ops `sum`, `count`, `avg`, `min`, `max`, `argmax`, `argmin`, `group_sum`, `group_count`, `lookup` (plus `diff`, `top`), `filter` (`non_null`, `positive`, `negative`), `pick` as the return column; headers are checked verbatim, the math runs in `derived.compute` with row evidence; `LLMDerivation.feasible` / `reason` replace `not_found`; one corrective re-binding on `column_ambiguous`; a refused binding is shared per key (`_Shared.failed`); a verbatim planner header decides when structure cannot, only if its cells read as amounts.
  2. Universal slot types: `IRField.slot_type` (currency, number_count, percentage, date_period, entity_name, boolean, free_text), set by the IR model and fixed by `ir_builder.slot_type`; `SLOT_FORMAT` lines in the extraction specs; verifier code `slot_type_mismatch`. `IR_BUILDER_VERSION` 10.
  3. Feedback escalation: the thinking retry names each rejected value and code (or `quote_not_verified`) and the slot type; a high-score miss names the best chunks; `_ESCALATED` skips an identical escalation in one run (`think_escalation_skipped`).
  4. Context hygiene: `curate` drops 0.0-score chunks unless nothing scored; `with_neighbors` removed, its budget goes to ranked hits (`BATCH_FIELD_HITS` 4); a table whose header is too wide to repeat is chunked as `header: cell` pairs.
- **Exit:** failing tests first for each item; `uv run ruff check .`, `uv run ruff format --check .`, `uv run alembic check`, `uv run pytest tests/unit tests/integration tests/security` green; `/ponytail-review`, `/ecc:quality-gate`.
- **Status:** **Complete** (2026-11-28). New tests: `tests/unit/test_table_planner.py`, `tests/unit/test_slot_types.py`; additions to `test_derived.py`, `test_think_escalation.py`, `test_retriever.py`, `test_chunker.py`. Tests changed for the new behaviour: binding fixtures use `feasible`; a failed first binding is now reused without a call (`test_derived_resolution.py`); `test_unknown_column_fails_closed` scripts the correction; retrieval tests assert ranked hits and no neighbors (`with_neighbors` tests removed). Found by the gate: dropping 0.0 neighbors lost a seeded conflict's second chunk (a conflict became `populated`), fixed by giving the neighbor budget to ranked hits. `/ponytail-review`: 2 must-fix fixed TDD (every `number` slot was told it is a whole count; wide-header rows lost cells past the header), plus a misleading `quote_not_verified` note, a stale docstring and balance columns offered in the correction. Gate: `uv run ruff check .` all checks passed; `uv run ruff format --check .` 225 files already formatted; `uv run alembic check` no new upgrade operations detected; `uv run pytest tests/unit tests/integration tests/security` 2507 passed; `/ecc:quality-gate` exit 0 on the 16 changed Python files. Not run: template re-sync at IR v10, a live finance re-run, the live bench (retrieval without neighbor chunks is unmeasured live). Known limits: a whole currency-word amount ("USD 5") is not read as an amount; a bare 4-digit value passes a date_period slot as a year; boolean slots have no check; the escalation memo lives for one run.

## Phase 31: Parser Audit (Furniture Layer, Headerless Tables, Row Pages)

Cause: a standalone parser audit (no LLM, no mapping) of the live procurement review and finance statement PDFs, output in `data/parser_eval/` and checked number by number against the PDF text layer: every table, cell, amount and date was extracted and aligned, but (1) Docling page headers and footers never reached the parser, because `iterate_items()` returns only the body layer: the report's reference/version line and the statement issuer's address and tax id were lost, against `system-design.md` § 2 regions; (2) a headerless key/value table had its first row promoted to header, so its rows were keyed by data and that row was missing from `ChunkPayload.rows`; (3) a table joined across 3 pages cited page 1 for every chunk (34 of 42 statement rows on the wrong page). Also: `_split_merged` caps a line at `MAX_LINE_CELLS` 200 and stops a prefix search early (crafted input cannot cost cubic time). Every fix is domain-agnostic.

- **Entry:** Phase 30 complete (`phase-30-table-planner-and-slot-types` at `a96c2b5`).
- **Plan:** PDF items from body + furniture layers; `join_split_tables` before `drop_repeated`; headerless when no banner and no `column_header` cell; `ParsedElement.row_pages` set by the join, table chunks cite their first row's page.
- **Exit:** failing tests first for each item; `uv run ruff check .`, `uv run ruff format --check .`, `uv run alembic check`, `uv run pytest tests/unit tests/integration tests/security` green; `/ponytail-review`, `/ecc:quality-gate`; standalone audit of both PDFs clean.
- **Status:** **Complete** (2026-11-28). New tests in `tests/unit/test_docling_tables.py` (furniture header/footer parsed; a running furniture header keeps one copy and the 3-page table still joins; a table with no `column_header` cell is headerless; a banner table without header flags keeps its caption and one empty header; joined tables record `row_pages`, a one-page table has none) and `tests/unit/test_chunker.py` (split joined-table chunks cite their first row's page); the fake converter now honours `included_content_layers` and flags row 0 as `column_header`. `/ponytail-review`: no must-fix; added the banner/headerless test and two `shortcut:` notes (exact-text running headers, trusted TableFormer header flags). Gate: `uv run ruff check .` all checks passed; `uv run ruff format --check .` 225 files already formatted; `uv run alembic check` no new upgrade operations detected; `uv run pytest tests/unit tests/integration tests/security` 2514 passed; `/ecc:quality-gate` exit 0 on the 5 changed Python files. Standalone audit: procurement 4 pages, 9 tables, all cells and numbers match; finance 4 pages, 42/42 transactions joined across 3 pages with correct amounts, DR/CR and balances. Known limits (not fixed, layout heuristics): stacked label/value blocks (`Customer` / `Product` / `CLABE` beside one merged value item) and summary sub-lines (`16 items`) stay unpaired body text; a right-column block can follow a table in Docling's reading order; lead-in lines ending in `:` can become section headings; `Table N – …` captions below a table are separate text; footers (issuer address, tax id) stay out of chunks by the Phase 27 decision.

## Phase 32: Procurement IR Rebuild at v10 (Slot-Type Hint, Broken-Reply Feedback, Reply Cap, Records Tables)

Cause: the procurement template never rebuilt at `IR_BUILDER_VERSION` 10 (`template_sync_failed`, `LLMInvalidOutput`, no reason logged), so the library row stayed at v9. Reproduced live on Qwen3-14B (`mlx_lm.server`), each slide's exact batch prompt: (1) slide 4 (a chart, not a KPI grid): the model wrote `"slot_type": "chart"`, its `expected_type`, outside `SlotType`, and the temperature-0 retry repeated it byte for byte; (2) slide 8: a corrupted key (`"section:` for `"section_path":`) broke the JSON, `extract_json` then returned the reply's first nested field object, so the retry was told `fields: missing` instead of invalid JSON and failed again; (3) slide 6: an empty 5x6 supplier table written as 30 `fill_cell` fields ran past the 4096-token reply cap and was cut off; built that way it mapped 25 of 30 cells `missing` where v9's one `fill_table_rows` field filled 5 rows. Every fix is domain-agnostic.

- **Entry:** Phase 31 complete (`phase-31-parser-audit` at `b943cae`).
- **Plan:**
  1. `slot_type` is a hint: in `ir_builder.LLMIRField` an out-of-set value reads `None` (`slot_type()` re-derives it); the stored `IRField` stays strict.
  2. `llm.gateway.complete_json` logs `llm_reply_invalid` (schema path + pydantic error type; an `extra_forbidden` path drops the invented key's name; never values).
  3. `extract_json` never returns an object nested inside an earlier one that did not parse: a broken reply fails as `json_invalid`.
  4. `WIDE_REPLY_TOKENS` = 8192 from a 32k window (4096 below), so a 40-anchor IR batch fits.
  5. `_repair` drops `fill_cell` fields covering two or more body rows of an empty records table (`_row_tables`); `_empty_tables` adds its one `fill_table_rows` field. `IR_BUILDER_VERSION` 11.
- **Exit:** failing tests first for each item; `uv run ruff check .`, `uv run ruff format --check .`, `uv run alembic check`, `uv run pytest tests/unit tests/integration tests/security` green; `/ponytail-review`, `/ecc:code-review`, `/ecc:quality-gate`; both library templates rebuild at v11; Gate 2 for procurement (and finance, rebuilt by the bump).
- **Status:** **Complete** (2026-11-28). New tests: `test_ir_builder.py` (an out-of-set slot-type hint builds in one call; an empty table filled cell by cell becomes one `fill_table_rows` field; version 11), `test_llm_gateway.py` (invalid replies log paths and types, never values or an invented key; a broken reply is never read as a nested object; the reply cap by window). Tests changed for the new behaviour: five gateway tests pin `WIDE_REPLY_TOKENS` at the 32k default. `/ponytail-review`: 1 must-fix fixed TDD (an invented key's name, possibly document text, reached the `llm_reply_invalid` log). `/ecc:code-review`: approve, no findings (items 1–2; items 3–5 reviewed inline: brace-depth cost, the 32k budget prompt + reply + think ≤ 28,672 tokens, one deliberate cell kept). Gate: `uv run ruff check .` all checks passed; `uv run ruff format --check .` 225 files already formatted; `uv run alembic check` no new upgrade operations detected; `uv run pytest tests/unit tests/integration tests/security` 2521 passed; `/ecc:quality-gate` exit 0 on the 4 changed Python files. Live: both templates rebuilt at v11 (`template_sync` failed 0; slide 8's first reply failed `json_invalid` and its retry passed). Gate 2 (`data/parser_eval/gate2_*_v11.json`): procurement 89 fields, 80 populated / 2 partial / 7 missing (v9: 81 / 2 / 6; the scorecard is one `fill_table_rows` field again, 5 rows; the −1 is IR wording after the rebuild: the slide 1 date slot is now `date` and not found, the KPI summary `replace_text` and partial, the key message now populated); finance 119 fields, 62 / 17 / 40 (v10: 61 / 16 / 42); quotes not in the chunk text 0 for both. Not run: the live bench. Known limits: the 8k/16k reply (4096 tokens) holds ~30 fields, so a 30+-field slide there is still cut off; the new log shows the finance derived binder's reply failing `derivation: value_error` 13 times (statuses unchanged from v10, not investigated); `LLMInvalidOutput` still reports `upstream_unavailable`.

## Phase 33: Ingestion and Validation Hardening (Pre-Indexing Quality Check)

Cause: a gap audit of ingestion against canonical-representation and pre-indexing-validation principles (DocForge architecture audit). Confirmed gaps: nothing checked a parse before it was chunked and indexed, so an image-only or empty source ended `indexed` with 0 chunks and no signal; Docling's `ConversionStatus` was never read (`PARTIAL_SUCCESS` swallowed); no check for missing pages, ragged tables or garbled text; no test for an empty cell inside a table joined across pages. Present already (no change): structured tables are the master form (`parsed/{id}.json`, Markdown only in chunk text), empty cells kept as `""`, `row_pages` for joined tables, repeated header rows dropped by the join, PDF `bbox`, XLSX cached values. Every check is domain-agnostic and deterministic.

- **Entry:** Phase 32 complete (`phase-32-procurement-ir-v10` at `b1ddd24`).
- **Plan:** `ingestion/quality.assess` sets `ParsedDocument.quality` (`success` / `needs_review` / `failed`, warning codes `no_text`, `partial_conversion`, `empty_pages`, `low_text`, `ragged_table`, `garbled_text`) in `parse_and_chunk` before chunking; `failed` raises `NoText` (`error_code` `no_text`, not retried); the `ingest_document` job result gains `quality`; `parse_quality` log (codes only). No migration.
- **Skipped, by decision (no consumer or already handled):** merged-cell span metadata, `source_method` (OCR is always on), raw-vs-normalized text, a `heading_path` list, XLSX formulas (RAG needs the cached values, kept), DOCX headers/footers (footers stay out of chunks, Phase 27), PPTX notes, golden parser files (real documents stay out of git; fake-converter and fixture tests pin rows exactly), a `needs_review` document status (needs a column; the job result carries it).
- **Exit:** failing tests first; `uv run ruff check .`, `uv run ruff format --check .`, `uv run alembic check`, `uv run pytest tests/unit tests/integration tests/security` green; `/ponytail-review`, `/ecc:code-review`, `/ecc:quality-gate`; Gate 1 (standalone parser + validator audit of both PDFs); Gate 2 (both templates) and the live bench against the Phase 32 baselines.
- **Status:** **Complete** (2026-11-28). New tests: `tests/unit/test_quality.py` (each warning and status, fixed order, only `partial_conversion` carried over, old parsed JSON loads, a zero-text parse raises `NoText`), `test_docling_tables.py` (Docling `PARTIAL_SUCCESS` gives `partial_conversion`; an empty cell in a joined continuation stays in its column), `tests/integration/test_ingestion_e2e.py` (a whitespace-only upload fails `no_text`, job and document, one attempt). Tests changed for the new behaviour: the ingest job result now carries `quality` (`test_ingestion_indexing.py`, `test_ingestion_e2e.py`); the fake converter has a conversion status. `/ponytail-review`: 1 must-fix fixed TDD (any earlier warning was carried over as `partial_conversion`). `/ecc:code-review`: approve. Gate: `uv run ruff check .` all checks passed; `uv run ruff format --check .` 227 files already formatted; `uv run alembic check` no new upgrade operations detected; `uv run pytest tests/unit tests/integration tests/security` 2544 passed; `/ecc:quality-gate` exit 0 on the 9 changed Python files. Gate 1 (standalone parse + validator): procurement `success`, 4/4 pages with elements, 9 tables, none ragged, 2 empty cells kept; finance `success`, 4/4 pages, 2 tables (the 3-page transaction table joined to 46 rows x 5 cols), none ragged, 14 empty cells kept; numbers missing from the parse unchanged from Phase 31 (furniture/footer only). Gate 2 (IR v11, `data/parser_eval/gate2_*_p33*.json`): procurement 80 / 2 / 7, identical to Phase 32; finance 53 / 18 / 48 and, re-run, 53 / 21 / 45, against 62 / 17 / 40 at Phase 32 and 63 / 21 / 35 for a control run of the Phase 32 commit (`b1ddd24`) made after them; the chunk payloads of both codes are byte-identical (26,867 bytes of JSON, every field) and the diff touches only the parse path, so the 53–63 spread is run-to-run variance of the live model and retrieval on identical inputs, not this phase (one row group, `credit_*_2`, flipped the same way in both pairs); quotes not in the chunk text 0 in every run. Bench (`uv run pytest tests/eval/bench -m eval`): 1 passed, overall field accuracy 0.92 (23/25), populated-but-wrong 0, rows aligned 3/3, fabricated citations 0, identical to Phase 31. Known limits: `needs_review` is in the job result and the `parse_quality` log only, not on the document row or in the UI; `MIN_CHARS_PER_PAGE` and `GARBLED_RATIO` are tuned on two PDFs; `empty_pages` and `low_text` are PDF-only (an image-only slide or a picture page with only a footer is not flagged); finance mapping varies ±5 populated between identical runs, so Gate 2 deltas under that are noise.

## Phase 34: Derivation Binding Fix and End-to-End `needs_review` Surfacing

Cause: (1) every Phase 32/33 finance Gate 2 run logged 13 `llm_reply_invalid` warnings `derivation: value_error`: the binder reply (`LLMDerivation.derivation`) was validated by the strict `Derivation._consistent` cross-field check before `engine._with_intent` fixed the op and tag from the slot's names and cleared the fields that op does not take, so a binding code would have fixed (a `group_by`, `rank`, `pick` or `minus` the model set for an op code then replaced) was refused, retried and could end `llm_error`; not a numeric-parsing failure. (2) Phase 33's known limit: `needs_review` reached only the job result and a log line, not the document row, the API or the chat.

- **Entry:** Phase 33 complete (`phase-33-ingestion-hardening` at `858ed84`).
- **Plan:** `templates.schemas.DerivationDraft` (the fields, no cross-field check) is the binder reply shape; `Derivation` adds `_consistent`; `_with_intent` normalizes and strictly validates on both the intent and the no-intent path, a binding still inconsistent after that fails closed `derivation_inconsistent` (code only). `documents.quality` (jsonb, nullable; migration `0004`) holds the `Quality` dump: written on `indexed`, cleared on `parsing`, `{"status": "failed", "warnings": ["no_text"]}` on a `no_text` failure; `DocumentOut.quality`; the Pipe chat adds one notice naming the warning codes when a waited-on ingest ends `needs_review` (reaches Open WebUI and the custom UI, which has no document list).
- **Exit:** failing tests first; `uv run ruff check .`, `uv run ruff format --check .`, `uv run alembic check`, migration upgrade/downgrade, `uv run pytest tests/unit tests/integration tests/security` green; `/ponytail-review`, `/ecc:code-review`, `/ecc:quality-gate`; Gate 1 (both PDFs + a synthetic degraded PDF); Gate 2 (both templates, finance `derivation: value_error` count 0) and the live bench against the Phase 33 baselines.
- **Status:** **Complete** (2026-11-28). New tests: `tests/unit/test_derived_mapping.py` (the binder reply accepts each of 7 drafts the strict check refuses; `_with_intent` normalizes a draft for the intent op and on the no-intent path, keeps the binder's tag on a no-intent `diff` with `minus`, and fails closed `derivation_inconsistent`; `_bound` takes a stray `group_by` with one LLM call, no retry), `tests/integration/test_ingestion_e2e.py` (a synthetic two-page low-text PDF, `tests/fixtures/sources.low_text_pdf`, through the real ingest job: `documents.quality` and `GET /v1/documents/{id}` both `{"status": "needs_review", "warnings": ["empty_pages", "low_text"]}`, null before parsing; a normal ingest stores the job's quality; a `no_text` failure stores `failed`/`no_text`), `tests/integration/test_pipe_api.py` (a waited-on `needs_review` ingest, and an already-indexed referenced one, each warn once by filename). Tests changed for the new behaviour: the `DocumentOut` key set gains `quality`. `/ponytail-review`: no must-fix; fixed TDD: the notice also covers an already-indexed referenced document (a deduplicated re-upload never warned); skipped by decision: dropping a sign filter for a count (it would count every row: fail closed instead). `/ecc:code-review`: approve; fixed TDD (LOW): a no-intent `diff` with `minus` kept the binder's tag before this phase, kept again. Gate: `uv run ruff check .` all checks passed; `uv run ruff format --check .` 228 files already formatted; `uv run alembic check` no new upgrade operations detected; `alembic downgrade -1` / `upgrade head` 0004 -> 0003 -> 0004 clean; `uv run pytest tests/unit tests/integration tests/security` 2558 passed (3 of 4 full runs; one run had 1 unnamed failure that did not recur, the ingest-indexing tests are order/DB-timing flaky, seen on the Phase 33 baseline too); `/ecc:quality-gate` exit 0 on the 14 changed Python files. Gate 1 (standalone parse + validator): procurement `success`, 4/4 pages, 9 tables, none ragged; finance `success`, 4/4 pages, 2 tables (46 x 5 joined), none ragged, 14 empty cells kept, both unchanged from Phase 33; the synthetic degraded PDF `needs_review` (`empty_pages`, `low_text`). Gate 2 (`data/parser_eval/gate2_*_p34*.json`): finance `derivation: value_error` 13 -> 0 and `llm_reply_invalid` 13 -> 0 in both runs, `llm_error` 1 -> 0; finance 59 / 19 / 41 and, on the final code, 63 / 19 / 37, against 53 / 18 / 48 and 53 / 21 / 45 at Phase 33 and 62 / 17 / 40 and 63 / 21 / 35 at Phase 32 (within the ±5 run-to-run spread); procurement 81 / 1 / 7 against 80 / 2 / 7; quotes not in the chunk text 0 in every run. Bench (`uv run pytest tests/eval/bench -m eval`): 1 passed, overall field accuracy 0.92 (23/25), populated-but-wrong 0, rows aligned 3/3, fabricated citations 0, identical to Phase 33. Known limits: the custom UI has no document list, so the warning is a chat notice (Open WebUI and the custom UI), not a badge; the notice repeats each turn an already-indexed degraded file is re-sent, like the failed-file notice.

## Phase 35: Dense Slide Batching (8k/16k Context Safety), Flaky Test Stabilization and Threshold Calibration

Cause: (1) a records group (tiles, numbered grids, lists) went to one `extract_records` call however many slots it had, and `_own_rows` checked all its rows in one `check_rows` call. Measured on the finance template: about 90 spec tokens and up to 180 reply tokens per slot, with a 1,171-token system prompt and a 402-token schema. So a 30-slot group overflows an 8k window: the prompt budget is 6,144 tokens, about 3,072 of them chunks, and the reply cap is 4,096. Loose batches were a fixed 12 slots at every window. (2) The "order/DB-timing flaky" ingest-indexing tests (Phases 33 and 34). Concurrent pytest runs share the `doc_intel_test` database, the `doc_chunks_test` collection and the job queue: `migrated_db` drops the database `WITH (FORCE)`, `empty_queue` deletes every job, `claim_next_job` claims any tenant's job and the collection is recreated per session. Two overlapping runs of the ingest modules failed 6 of 6 times (`NotFound`, `'queued' == 'succeeded'`, `Collection doc_chunks_test doesn't exist`), while 5 of 5 isolated sequential full runs passed. (3) The Phase 33 known limit: `MIN_CHARS_PER_PAGE` and `GARBLED_RATIO` were module constants tuned on two PDFs.

- **Entry:** Phase 34 complete (`phase-34-derivation-and-review-surface` at `79b2370`).
- **Plan:**
  1. `mapping.engine.slot_cap()` is the slots one call holds at `LLM_NUM_CTX`: the window left after the chunks (`_batch_tokens`) and `PROMPT_OVERHEAD_TOKENS`, divided by `SLOT_SPEC_TOKENS` + `SLOT_REPLY_TOKENS` (90 + 180), capped by `reply_tokens(num_ctx, False)` / 180. It is 7 at 8192, 22 at 16384 and 45 at 32768.
  2. `_batched_records`: a records group over the cap goes out in consecutive, evenly sized row batches. `_records_spec`/`extract_records` take `start`, so `n` stays global, and a record outside its batch's range is dropped. The batches are merged into one `LLMRecords` before verification, so the own-rows check, `_record_results`, the list collapse and escalation see the whole group. A later batch's user message names its range. The system prompt and every unbatched message are unchanged. Logged as `group_batched` (counts only).
  3. Loose batches hold `min(MAX_BATCH_SLOTS, slot_cap())` slots.
  4. `_own_rows` slices `check_rows` the same way, and an unusable slice keeps its rows.
  5. `tests/conftest.py` `pytest_sessionstart` takes an exclusive `fcntl` lock on `<tmp>/<TEST_DB_NAME>.lock`, so a second same-named run waits for the first and runs with `TEST_RUN_ID` set stay parallel.
  6. `PARSE_MIN_CHARS_PER_PAGE` (50) and `PARSE_GARBLED_RATIO` (0.01) become Settings. The defaults are kept: a one-page cover of about 60 words and a numbers-only table page both pass.
- **Skipped, by decision:** a scheduler or token counter per call (the measured per-slot cost suffices); a per-batch `llm_error` (one bad batch fails the group, a marked shortcut); splitting a single row wider than the cap (a marked shortcut); a database per process for tests (it leaks databases and collections when a run crashes; the lock serializes instead).
- **Exit:** failing tests first; `uv run ruff check .`, `uv run ruff format --check .`, `uv run alembic check`; `uv run pytest tests/unit tests/integration tests/security` green twice, plus 10 consecutive runs of the ingest-indexing modules; `/ponytail-review`, `/ecc:code-review`, `/ecc:quality-gate`; Gate 1 (both PDFs plus the degraded PDF); Gate 2 (both templates, and finance at `LLM_NUM_CTX=16384` to exercise batching); the live bench.
- **Status:** **Complete** (2026-11-28).
  - **New tests:**
    - `tests/unit/test_slot_cap.py` (12): the cap at 8k/16k/32k; a 32-slot 8x4 grid at 8k and 16k splits into even batches with global `n`, each call within the cap, every value, quote and the IR order kept; a stray out-of-range record is dropped; under the cap there is one call from `n=1`; loose batches hold 7 at 8k and 12 at 32k; the row check is sliced evenly, and an invalid slice keeps only its own rows; a later batch names its range, and an unbatched message is unchanged.
    - `tests/unit/test_run_lock.py`: a child process cannot take the session lock.
    - `tests/unit/test_quality.py`: 50 and 49 characters on a page; a cover page; a numbers-only table; 10 and 11 garble characters in 1,000; a scan-like PDF; mojibake; both env overrides.
  - **`/ecc:code-review`:** approve. 1 MEDIUM fixed TDD: the row check was still one call over all rows.
  - **`/ponytail-review`:** ship. 1 nice-to-have applied: the `think` flag is now one line.
  - **Fixed after the first Gate 2:** the records-prompt sentence first went to every group. In that run one finance escalation produced 2 `json_invalid` replies, so the sentence moved into the user message of later batches only, and unbatched prompts are byte-identical to Phase 34. That fix was written together with its 2 tests, not failing-first.
  - **Gate:**
    - `uv run ruff check .`: all checks passed. `uv run ruff format --check .`: 230 files already formatted. `uv run alembic check`: no new upgrade operations detected.
    - `uv run pytest tests/unit tests/integration tests/security`: 2585 passed in both final runs.
    - The ingest-indexing modules (`test_ingestion_indexing.py`, `test_ingestion_e2e.py`): 23 passed in each of 10 consecutive runs.
    - Overlapping run pairs: 6 of 6 failed before the lock and 6 of 6 passed after it (42 passed each).
    - `/ecc:quality-gate`: exit 0 on the 8 changed Python files.
  - **Gate 1:** procurement `success`, 4/4 pages, 9 tables, none ragged; finance `success`, 4/4 pages, 2 tables (46 x 5 joined), none ragged, 14 empty cells kept; the degraded PDF `needs_review` (`empty_pages`, `low_text`). All unchanged from Phase 34.
  - **Gate 2** (`data/parser_eval/gate2_*_p35*.json`):
    - At 32k no group batched (the largest group is 24 slots, the cap is 45). Procurement 81 / 1 / 7, identical to Phase 34. Finance 62 / 19 / 38 against 63 / 19 / 37 (within the ±5 spread).
    - At 16k the 24-slot receipts/payments grid batched (2 batches, on the first pass and on its escalation). Finance came out 58 / 14 / 46 and 1 conflict: the batched grid 8 partial / 16 missing against 12 / 12 at 32k, and the other slots 4 fewer populated. The narrower window shrinks every call's chunk budget, and there is no Phase 34 run at 16k to separate the two.
    - `llm_reply_invalid` 0, `derivation: value_error` 0 and `llm_error` 0 in every final run. Quotes not in the chunk text 0.
  - **Bench** (`uv run pytest tests/eval/bench -m eval`): 1 passed. Overall field accuracy 0.92 (23/25), populated-but-wrong 0, rows aligned 3/3, fabricated citations 0, identical to Phase 34.
  - **Known limits:** the per-slot costs (`SLOT_SPEC_TOKENS`, `SLOT_REPLY_TOKENS`) are measured on one template; a row wider than the cap is sent whole; one bad batch fails its whole group `llm_error`; the test lock is POSIX-only (`fcntl`).

## Phase 36: Tiered Quote Verification, Escalation Gating and DOCX Table De-duplication

Cause: a live `run_mapping` of `procurement_test_template.pptx` over an unstructured `.docx` (`HarbourLink_Procurement_Unstructured_Test_Document.docx`) took 39 min (37 populated / 23 partial / 29 missing of 89), and 0 of its 17 `think_escalation` calls changed a status. Diagnosis (read-only parse and in-process replays against the run's own Qdrant points): (1) every `verification_rejected` was `quote_not_in_chunk`, and the rejected quotes were verbatim in *another retrieved* chunk: the model cited the best-scored chunk's id (or a mangled id) for a line of a different chunk, which `_located` never searched (only the cited chunk and its ±1 neighbors), so a thinking retry made the same slip; (2) Docling's Word backend hangs a rich cell's paragraphs (a bold header, an italic or multi-paragraph cell) under its `TableItem`, and `iterate_items` walked into them, so each of the 4 tables came back twice: once as a table and again as one loose paragraph per cell, header labels detached from values (163 elements, 19 chunks; 145 and 18 after the fix); (3) with the quotes verifying, the KPI tiles showed one figure in both a tile's value and its caption (`3.84m` / `AED 3.84m`), which the tile rule compared only as text.

- **Entry:** Phase 35 complete (`308f584`).
- **Plan / done:**
  1. `verifier.loose_span` (Tier 2): formatting-insensitive match (case, Markdown, punctuation, dashes, number/currency spacing; `.`/`,` and spaces kept only between digits), the stored quote is the matched source span.
  2. `engine._pools` / `_located`: Tier 1 then Tier 2, in the cited chunk and its neighbors, then any other retrieved hit; never an unretrieved chunk.
  3. `verifier.anchored_span` / `engine._cited` (Tier 3): a `_short` value of a `_structured` slot whose quotes all fail is cited by the one source line that states it (numbers, or whole words) and the quote's anchors (its other numbers, or half its content words); at most `partial`.
  4. `engine._escalation_skip`: a `verification_failed` escalation of structured slots only, whose codes are all `quote_not_in_chunk` (groups: no semantic note), is skipped (`structured_slot`); semantic rejections still escalate; circuit breaker `THINK_ESCALATION_MAX_FUTILE` (4, `circuit_open`); `STRUCTURED_THINK_TOKENS` 512 for structured slots.
  5. `verification_rejected` carries text-free `quotes` facts; `LOG_REJECTED_QUOTES` (default false) adds the quote and a chunk snippet for local debugging (NFR-6 exception).
  6. `docling_parser._in_table`: a table's child items other than its captions and footnotes are not emitted again.
  7. `engine._off_topic_contact` (`off_topic_contact`; synthesized items backed only by contact lines dropped; typed values never checked; phones need 9+ digits, extensions `ext.`/`extension:`), `engine._same_figure` (a tile caption restating its value's number in another form is dropped) and `engine._shared_figures` (one figure in the same slot of 2+ cards is `partial` in each).
- **Skipped, by decision:** parsing pipe-separated prose lines as tables (heuristic, risk of false tables); attaching a preceding short line as a table caption; a per-language contact vocabulary beyond EN/ES; a retrieval-score gate for verification failures (a failure means a candidate was found; the breaker covers waste).
- **Exit:** failing tests first; `uv run ruff check .`, `uv run ruff format --check .`, `uv run alembic check`; `uv run pytest tests/unit tests/integration tests/security`; `/ponytail-review`, `/ecc:code-review`, `/ecc:quality-gate`; live E2E on the HarbourLink `.docx` against a baseline run of `308f584` with the same driver.
- **Status:** **Complete** (2026-11-29).
  - **New tests:** `tests/unit/test_tiered_verification.py` (39): Tier 2 matches (pipes/emphasis, currency spacing, dashes and punctuation) and refusals (a changed number, `91.2` vs `912`, reordered words, too short, word boundaries, `10-12` never `1012`); Tier 3 citations (a synthesized label around the right figures, a restated level, a row written as prose) and refusals (an invented number, anchors nowhere, a level the chunk never states, a whole-word value only, a too-long quote, an ambiguous anchorless line); through `map_field`: a reformatted quote stores the source span, a Tier 3 value is `partial` with the source line, an invented value stays `missing`; `_structured` / `_short`; the circuit breaker (opens at 4, resets on a success or a group that filled more cells, `0` never opens); the structured-slot gate only for `quote_not_in_chunk`; the budget; contact details (rejected unless asked, contract extensions and signed numbers are none, synthesized contact items dropped); tile captions in two forms; a figure shared by two cards (a shared level word kept). `tests/unit/test_parsers.py`: a Word table with bold, italic and two-paragraph cells comes back once.
  - **Tests changed for the new behaviour (cause: the live mis-citation finding):** the "unretrieved chunk" tests in `test_charts.py`, `test_row_groups.py`, `test_slot_records.py`, `test_synthesis.py` and `test_slot_rules.py` now hold the quote only in an unretrieved chunk (the same text in a retrieved chunk is credited to it, pinned in `test_slot_rules.py` and `test_charts.py`); `test_verifier_retry.py` (an uncited id is credited to the holder with no retry; budgets per slot type; the `quotes` facts and the opt-in debug fields); `test_think_escalation.py` (`UNVERIFIED` is a wrong value with a real quote, `number_not_in_quote`; structured slots think within 512; a chart or table verification failure and a structured `quote_not_in_chunk` failure are not escalated; a mis-cited quote verifies with no retry).
  - **`/ponytail-review`:** 4 findings, all fixed: a contract "extension 12 months" read as a phone extension (must-fix); a group escalation that filled more cells counted as futile; pool-first tier order; a parameter type. **`/ecc:code-review`:** approve, no CRITICAL/HIGH; fixed TDD: a signed space-grouped number read as a phone (MEDIUM), a Tier 2 match inside a longer number (LOW); left as stated behaviour: the breaker also covers conflict and high-score-miss escalations and stays open for the run.
  - **Gate:** `uv run ruff check .`: all checks passed. `uv run ruff format --check .`: 231 files already formatted. `uv run alembic check`: no new upgrade operations detected. `uv run pytest tests/unit tests/integration tests/security`: 2628 passed. `/ecc:quality-gate`: exit 0 on the 13 changed Python files.
  - **Live E2E** (in-process driver, `procurement_test_template.pptx` at IR v11, MLX Qwen3-14B-4bit, `data/parser_eval/gate2_harbourlink_{base,p36,p36b}.json` and `e2e_*.log`):

    | | baseline `308f584` | Phase 36 run 1 | Phase 36 final |
    |---|---|---|---|
    | runtime | 46.0 min | 22.6 min | 25.6 min |
    | populated / partial / missing / conflict | 32 / 17 / 40 / 0 | 43 / 22 / 24 / 0 | 46 / 24 / 18 / 1 |
    | `think_escalation` calls / status changed | 33 / 1 | 4 / 0 | 7 / 2 |
    | thinking time | 1,359 s | 69 s | 331 s |
    | escalations skipped (`structured_slot` / `circuit_open`) | - | 4 / 9 | 2 / 0 |
    | `quote_not_in_chunk` rejections | 27 | 8 | 0 |
    | stored quotes not in the chunk text | 0 | 0 | 0 |

    Run 1 ran the code before the last review fixes and `_shared_figures`. The user's own run of `308f584` on this document: 39 min, 37 / 23 / 29, 0 of 17 escalations changed a status.
  - **Known limits:** the remaining `missing` slots are mostly in the source but not in a parsed table: the "near-term diary" and tracker status lines are pipe- or space-separated prose (upcoming award categories and values are `derived` and find no table; three pipeline stages), and three risk levels sit in heat-map prose; the agenda description, one KPI status and the three tile captions (dropped as restating their value) are genuinely not in the source. Content drift remains model-side (one savings figure offered for three tiles, now `partial` in each). The contact vocabulary is EN/ES; Tier 3 does not cover record groups (they keep `_cited_lines`); the breaker is per run and order-dependent.

## Phase 37: Missing-Slot Recovery (Derivation Grouping, Retry Context, Record Tier 3, Computed Statuses, Prose Fallback)

Cause: the user's live runs `ef1ac379` (HarbourLink procurement `.docx`, 24.3 min, 40 / 23 / 24 / 2 of 89) and `6734ff76` (finance statement PDF, 22.3 min, 61 / 19 / 39 / 0 of 119). Diagnosis (read-only `mapping_runs.results`, `documents`, `library_templates.anchor_map`; a baseline E2E of `f45cba5` in a temporary worktree with `LOG_REJECTED_QUOTES=true`; offline `derived` probes on the parsed chunks): (1) finance `NUMBER OF CREDITS`/`DEBITS` and `LARGEST DEBIT` failed `column_missing` from a misnamed binder header, and every category rank past 1 failed `rank_out_of_range`, because `derived._sep` needed the `·` delimiter in every Description cell (one `Payroll …` row has none, and a `14:36` time vetoed it), so the LLM-sort fallback grouped rows into one; (2) `closing_balance_2/3` failed `mixed_tags`: the binder summed the CR/DR amount column for a closing balance (netting it would give the net movement, a wrong number), while the statement prints `New balance`; (3) the title/period/subtitle `quote_not_in_chunk` with `cited_retrieved: false` and `word_share: 0.0`: `_retry_roles` (and `map_batch.alone()`, a lone opening-unit synthesis slot) re-retrieved without the pinned opening chunks while echoing the first pass's quotes; no prompt example was cited; (4) pipeline award/contract counts were dropped by the deck-wide `slot_role` check because three stages state `3`; (5) the upcoming-awards grid is `derived` but sits on pipe-separated diary prose: the binder correctly found no table; (6) the KPI status column has an explicit key on the slide (`On track ≥ target · At risk within 5% · Off track > 5% from target`) that nothing evaluated; (7) records whose quote was a reformatted row had no Tier 3.

- **Entry:** Phase 36 complete (`f45cba5`).
- **Plan / done:** `derived._sep` at ¾ coverage, whole-cell labels `partial`; `_group` prefers a repeating non-date column, then a delimited one; one corrective re-binding on `column_missing` and on a `where` that keeps no row (a dropped filter is `partial`); a number slot's `top` ignores a misnamed `pick`; a ranked breakdown filtered to one group has the filter dropped by code (`partial`); `_Shared.beyond` ends a series' ranks past the last group without a call; `map_field(opening=)` on the three remap paths; record Tier 3; `_copied_records`, `_keyed_rows` (`_off_column`, one figure in two cells, copied rows); `_stated_times` for the role check; `_prose_fallback` (binder found no table, no table at all, or an intent-less derived slot whose computation failed; card siblings join the record; at most `partial`); `IRField.status_rule` + `ir_builder.status_key`/`status_rules` (`IR_BUILDER_VERSION` 12) + `engine.computed_statuses`; `echoes_spec` rejects a value restating its slot's own spec; `field_synthesis.md` allows row facts on table-only sources and never a computed figure. Details: system-design § 7.9, DECISIONS ADR-018/019 Phase 37 notes.
- **Skipped, by decision:** netting `mixed_tags` into a signed sum (a wrong figure for a balance slot); parsing pipe-separated prose into tables (the prose fallback extracts verified lines instead); per-language status-key words beyond EN (symbols are language-neutral); an LLM step to pick the row a column-shifted value belongs to (code demotes to `partial`).
- **Exit:** failing tests first; `uv run ruff check .`, `uv run ruff format --check .`, `uv run alembic check`; `uv run pytest tests/unit tests/integration tests/security`; `uv run pytest tests/eval/bench -m eval -s`; `/ponytail-review`, `/ecc:code-review`, `/ecc:quality-gate`; live E2E of both documents against a baseline of `f45cba5` with the same in-memory driver (`data/parser_eval/scripts/e2e37.py`, IR built in memory so `library_templates` is untouched).
- **Status:** **Complete** (2026-11-29).
  - **New tests:** `tests/unit/test_status_rules.py` (16: status-key parsing and refusals, rule attachment, the band per direction, `at most`/minutes words, a conflict or user-set operand, `StatusRule` validation, `_keyed_rows` column shift / one figure in two cells / copied rows, `_stated_times` role skip and its negative); `test_derived_resolution.py` (¾ delimiter coverage and whole-cell `partial`, two delimiters or a rare one never group, a delimited column over repeating dates, the rank short-circuit, a one-group filter dropped and `partial`, a multi-group filter kept); `test_derived_mapping.py` (re-binding on an empty `where` and a misnamed header, a dropped filter `partial`, a numeric `top` ignoring a misnamed `pick`, an intent-less derived slot extracted `partial`, an intent slot staying `missing`); `test_slot_records.py` (record Tier 3 and its refusals: an invented number, two equal lines; the prose fallback from pipe-separated lines and from a source without tables, a failed intent computation never falls back, a conflict kept, card siblings from the same line); `test_row_groups.py` (one span or one value set in two records → `partial`); `test_batch_mapping.py` (opening chunks on a lone synthesis slot and on an invalid batch reply; `echoes_spec` and a verbatim value kept); `test_synthesis_mode.py` (the table-only prompt rule, a row-quoted note verified, a computed net figure rejected).
  - **Tests changed for the new behaviour (cause: Phase 37 rules):** `test_slot_records.py` requoting (an uncited retrieved line now cites its record, `partial`); `test_derived_mapping.py` (a misnamed `where` gets its one re-binding); `test_derived_resolution.py` (a refused binding is still made once, the prose fallback then finds nothing; the ambiguous-grouping fixture has no delimiter); `test_ir_builder.py` (`IR_BUILDER_VERSION` 12); `tests/integration/test_derived_e2e.py` (a bare `total` also gets the prose fallback); the integration fakes of `map_field` accept the new `opening` keyword.
  - **Reviews:** `/ponytail-review` (2 must/should-fix, both fixed TDD: bare `min`/`most`/`least` read as limit directions; a `StatusRule` without a `meets` band); `/ecc:code-review` (code-reviewer agent: 2 HIGH, 3 MEDIUM, 2 LOW; fixed TDD: a re-binding dropping its `where` became a `populated` unfiltered total, computed statuses from user-set operands, a `conflict` overwritten by a computed status and relabelled by the prose fallback; documented as shortcuts: one status key per slide, `_stated_times` counting a label digit, a coincidental Tier 3 line capped at `partial`). Live runs then found and fixed (TDD) the spec echo, the copied KPI rows, the column shift and the one-group filter.
  - **Gate:** `uv run ruff check .`: all checks passed. `uv run ruff format --check .`: 232 files already formatted. `uv run alembic check`: no new upgrade operations detected. `uv run pytest tests/unit tests/integration tests/security`: 2677 passed (one earlier full run had 1 failure that did not reproduce in the next three runs; it ran while a live E2E loaded Postgres/Qdrant). `/ecc:quality-gate`: exit 0 on the 16 changed Python files. **Bench** (`uv run pytest tests/eval/bench -m eval -s`): 1 passed, field accuracy 0.92, populated-but-wrong 0.0, fabricated citations 0 (identical to Phases 34-36).
  - **Live E2E** (MLX Qwen3-14B-4bit, IR v11 baseline from `library_templates`, IR v12 built in memory; `data/parser_eval/gate2_{harbourlink,finance}_{p37base,p37j,p37l}.json`, `e2e_p37base.log`, `e2e_p37j.log`, `e2e_p37l.log`):

    | | procurement user run `ef1ac379` | procurement baseline `f45cba5` | procurement Phase 37 | finance user run `6734ff76` | finance baseline `f45cba5` | finance Phase 37 |
    |---|---|---|---|---|---|---|
    | runtime | 24.3 min | 23.3 min | 20.0 min | 22.3 min | 22.0 min | 15.9 min |
    | populated / partial / missing / conflict | 40 / 23 / 24 / 2 | 42 / 21 / 26 / 0 | 41 / 30 / 17 / 1 | 61 / 19 / 39 / 0 | 58 / 25 / 35 / 1 | 55 / 38 / 26 / 0 |
    | `derived_rejected` | n/a (no log) | 0 | 0 | n/a | 13 (`rank_out_of_range` 8, `column_missing` 3, `mixed_tags` 2) | 4 (`mixed_tags` 2, `column_missing` 1, `where_one_group` 1) |
    | `verification_rejected` | n/a | 3 (`slot_role` 2, `quote_not_in_chunk` 1) | 7 (`quote_not_in_chunk` 7, description quotes) | n/a | 1 | 2 |
    | LLM calls | n/a | 63 | 57 | n/a | 58 | 50 |
    | stored quotes not in the chunk text | - | 0 | 0 | - | 0 | 0 |

    Run-to-run spread on identical code (memory: Gate 2 finance variance): intermediate procurement runs gave 44 / 29 / 16 / 0 and 35 / 31 / 22 / 1, finance 62 / 24 / 33 / 0 and 61 / 25 / 33 / 0.
  - **Live E2E `_c2`** (Qwen3-14B-4bit on MLX, gold by class; 0 fabricated citations on all three). Avoidable = wrong / missing / partial:

    | | `_a7` | `_c2` |
    |---|---|---|
    | HarbourLink avoidable (wrong/missing/partial) | 13 (5/6/2) | 11 (5/5/1) |
    | procurement avoidable | 1 | 2 (wrong: `key_message_3` pick, `scoring_method_thresholds`) |
    | finance avoidable | 0 | 0 |
    | mapping wall-clock, HarbourLink | 1569 s | 1453 s (-7%) |
    | mapping wall-clock, procurement | 991 s | 1028 s (+4%, within run noise) |
    | mapping wall-clock, finance | 955 s | 928 s (-3%) |

    Changes behind `_c2`: `_passages` drops colon-ending lead-ins; verifier code `percent_unmarked` (a percent slot whose value has no `%` marker while its sentence states another percent; `points`/`pts`/`por ciento` count as markers); `_skip_lead_ins` / `_ordinal_lead_in` swap an assigned ordinal lead-in passage (First/Second/..., English and Spanish, 15 words or fewer, no digit, next passage has a digit) for the next passage (fixed HarbourLink decision row 1 live); `_passage_taken` also demotes a short typed quote found in a sibling's passage (token-boundary match `_quoted_in`); `_side_cell` rule note and `_whole_passage_text` (a `free_text` slot is never promoted to `populated` from owner/date cells or a ` | ` multi-cell value); `passage_assign.md` lead-in and topic rules; Phase 2: `check_memo` memoises byte-identical candidate/row/role check prompts within one `map_fields` run (temperature 0, run-scoped).
    Phase 2 negative results (ADR-021): prompt compression of `field_extract`/`slot_values`/`slot_records` saved 3-6% of words (about 1-2% prefill); with `STRUCTURED_THINK_TOKENS` 768 the combined run (`_c1`) regressed HarbourLink wrong 5 to 12 and procurement avoidable 1 to 8, so both were reverted. `STRUCTURED_THINK_TOKENS` stays 1024 (replay: 512 changed 4/15 passage assignments, 768 changed 1/15). `passage_assign.md` compression changed 4/15 assignments, not applied. Skipping the assignment call for one row / one passage rejected (the model may leave a row out).
    Still open on HarbourLink: `key_message_3` (off-topic pick, prompt-only, model noise), `supply_continuity_mitigation_action_1` (owner/due cell; the action cell lands in `risk_description_1`), `value_4` / `single_source_dependency_risk_description_3`, unstated gaps (scorecard period, pipeline evaluation count), `target_award_month_year_3` and `upcoming_awards_*_3` missing.

  - **Known limits:** remaining `missing` slots genuinely not in the source: the agenda/executive-summary descriptions (no agenda is stated), `total_spend` / `savings_delivered` / `spend_under_contract` tile captions (dropped as restating their value), the finance commentary slots that ask for trends the statement does not state, `number_of_periods`. Model-side: the KPI table's contract-coverage target (55.3, the eligible base, not 85.0%) and actual (45.6, the AED amount, not 82.4%) are picked from prose, `opening_balance_3` takes a brought-forward balance, `highest_spending_category` and the risk levels vary per run; the largest debit stays `column_missing` after its correction; the payment grid still fails verification more often than the receipt grid. The status key is English-worded; `_stated_times` counts every printed occurrence.

## Phase 38: Slot-Coverage Root Causes (Framing Synthesis, Grid Headings, Binder Direction Slips, Stated Balances, Drop Reasons)

Cause: the user's live runs `43f1c6e9` (HarbourLink procurement `.docx`, 42.0 min, 35 / 37 / 16 / 1 of 89) and `a7ea2b21` (finance statement PDF, 17.1 min, 63 / 32 / 24 / 0 of 119). Diagnosis (read-only `mapping_runs.results`, `template_irs.ir`; both runs used IR v11, so the server ran pre-Phase-37 code; a baseline E2E of `e45d20f` with `LOG_REJECTED_QUOTES=true`; an offline replay of the derive binder on the parsed tables): (1) the cover-slide `quote_not_in_chunk` with `cited_retrieved: false` was already fixed by Phase 37's `map_field(opening=)`: the baseline has no such rejection (the two `score: 0.0` chunks are the pinned opening chunks, fetched by id); (2) `ir_repaired dropped=30 anchor_count=39` was no lost anchor: it is Slide 6's 5×6 records body written as `fill_cell`, replaced by one `fill_table_rows` field, but the log carried a count only; (3) framing slots (`[What we will cover today]`, `[Short description N]`, `[Headline message …]`) were `extractive`, so no verbatim quote existed and their bounded-think retries rescued nothing; (4) the finance LARGEST RECEIPTS/PAYMENTS grids were extractive records (13 of 24 slots missing) because the IR model writes the shape name into `section_path` and the anchor context is the column label, so the ranking heading never reached the fields; (5) the binder stated the direction as `where {"tag": "DR"}` (`largest_debit_amount`, `column_missing` twice); (6) `closing_balance_2/3` were `derived` with no intent, `mixed_tags`, and only the prose fallback found `New balance` (capped `partial`); (7) the status-key cells escalated to bounded-think although code computes them.

- **Entry:** Phase 37 complete (`e45d20f`, not yet on `main`).
- **Plan / done:** `ir_repaired.reasons` (`_drop_reason`, one code per rule); `_FRAMING_WORDS` on the label only (description, summary, overview, headline, agenda; EN/ES) force `synthesis`; `_grid_headings` (pptx geometry: the nearest static text above a numbered grid inside its x-span, not one of its column labels; appended to `section_path` when it names a ranking and no other direction); `_stated_balance` (an intent-less `derived` balance is `extractive`); `_with_intent` folds a direction-only `where` into the tag (`intent_mismatch` against the slot's) and ignores `exclude_rows` of the other direction; `_escalation_skip` gate `status_rule`; `IR_BUILDER_VERSION` 13. Details: system-design § 5 and § 7.10, DECISIONS ADR-019 Phase 38 note.
- **Skipped, by decision:** a deck agenda or section framing the source never states (synthesis says `not_found`; writing one would be fabrication); tile captions under `[Value N]` (`[Total spend]`, still `echoes_spec` / unverified); netting `mixed_tags`; auto-dropping any unverified `exclude_rows` id (a genuine row changes the k-th row); `message` as a framing word (live, a key message is a sentence the source states: `spend_overview_key_message` went `populated` → `partial` → `missing` as synthesis, back to `populated` verbatim).
- **Exit:** failing tests first; `uv run ruff check .`, `uv run ruff format --check .`, `uv run alembic check`; `uv run pytest tests/unit tests/integration tests/security`; `uv run pytest tests/eval/bench -m eval -s`; `/ponytail-review`, `/ecc:code-review`, `/ecc:quality-gate`; live E2E of both documents against a baseline of `e45d20f` with the in-memory driver (`data/parser_eval/scripts/e2e37.py`).
- **Status:** **Complete** (2026-11-29).
  - **New tests:** `test_ir_builder.py` (drop reasons in `ir_repaired`; framing slots `synthesis`, numbered ones and a key message whose id names its section stay `extractive`; an intent-less derived balance `extractive`, a net movement and an intent-less average stay `derived`; a numbered grid takes the LARGEST heading above its column labels, a grid under a plain heading below a LARGEST tile does not); `test_derived_mapping.py` (a direction stated as a `where` is folded into the tag and populated in one call, a contradicting one fails closed, a real-header `where` is kept, a net movement never becomes one-sided, other-direction `exclude_rows` ignored, a same-direction exclusion still fails closed); `test_think_escalation.py` (a `status_rule` slot never thinks).
  - **Tests changed for the new behaviour (cause: Phase 38 framing words):** `tests/integration/test_mapping_e2e.py` renames its extractive fixture field `incident_summary` → `incident_cause`; `test_ir_builder.py` `IR_BUILDER_VERSION` 13.
  - **Reviews:** `/ponytail-review` (1 must-fix raised, a one-sided net movement from a folded tag; withdrawn after checking: `Derivation` refuses a tag on `diff`, kept as a regression test); `/ecc:code-review` (0 critical/high; medium: `message` as a framing word, confirmed live and fixed TDD; low: `ir_builder.py` size, pre-existing). Live runs then found and fixed (TDD) the other-direction `exclude_rows` and the section-name id match.
  - **Gate:** `uv run ruff check .`: all checks passed. `uv run ruff format --check .`: all files formatted. `uv run alembic check`: no new upgrade operations detected. `uv run pytest tests/unit tests/integration tests/security`: 2687 passed. `/ecc:quality-gate`: exit 0 on the 6 changed Python files. **Bench** (`uv run pytest tests/eval/bench -m eval -s`): 1 passed, field accuracy 0.92, populated-but-wrong 0.0, fabricated citations 0 (identical to Phases 34-37).
  - **Live E2E** (MLX Qwen3-14B-4bit; baseline `e45d20f` with IR v12, iterations with IR v13 built in memory, cached in `data/parser_eval/ir_13_*.json`; iteration 3 re-applied the corrected framing rule to that cache, flipping exactly `spend_overview_key_message`; outputs `data/parser_eval/gate2_{harbourlink,finance}_{p38base,p38a,p38b,p38c}.json`, logs `e2e_p38*.log`):

    | | user run (pre-Phase-37 code) | baseline `e45d20f` | iteration 1 | iteration 2 | iteration 3 |
    |---|---|---|---|---|---|
    | procurement populated / partial / missing / conflict | 35 / 37 / 16 / 1 | 34 / 34 / 21 / 0 | 35 / 38 / 16 / 0 | 36 / 39 / 14 / 0 | **39 / 34 / 15 / 1** |
    | procurement runtime | 42.0 min | 23.5 min | 22.6 min | 21.0 min | **20.4 min** |
    | finance populated / partial / missing / conflict | 63 / 32 / 24 / 0 | 57 / 39 / 23 / 0 | 89 / 16 / 14 / 0 | 88 / 17 / 14 / 0 | **89 / 19 / 11 / 0** |
    | finance runtime | 17.1 min | 16.6 min | 15.4 min | 15.7 min | **15.6 min** |
    | `ir_repaired` (IR build) | 30 / 39 dropped, no reasons | (cached IR) | 32 dropped: `records_cell` 30 of 39, `picture` 1 of 5, `rows_on_text` 1 of 22; 0 anchors lost | (cached) | (cached) |
    | `derived_rejected` | n/a | 4 (`mixed_tags` 2, `column_missing` 1, `where_one_group` 1) | 3 (`exclude_unverified` 2, `where_one_group` 1) | 1 (`where_one_group`) | 1 (`where_one_group`) |
    | bounded-think escalations (rescued) | n/a | 4 (0) | 3 (0) | 4 (1) | 5 (1) |
    | stored quotes not in the chunk text (verifier `normalize`) | - | 0 | 0 | 0 | 0 |

  - **Live E2E, iterations 4+** (MLX Qwen3-14B-4bit only; avoidable (wrong) against gold; `data_granularity` rescored as synthesis and 3 finance slots `by_design`, so the baseline column is 38, not 41):

    | | baseline `_p39d` | `_p40a` | `_p40b` | `_p40c` | `_p40d` | `_p40e` | `_p40f` (final code) |
    |---|---|---|---|---|---|---|---|
    | HarbourLink | 16 (9) | 18 (11) | 24 (15) | 21 (12) | 20 (11) | 19 (11) | 20 (11) |
    | procurement PDF | 4 (0) | 3 (1) | 3 (1) | 3 (1) | 0 (0) | 0 (0) | 0 (0) |
    | finance | 18 (4) | 9 (2) | 4 (0) | 0 (0) | 0 (0) | 0 (0) | 0 (0) |
    | conflicts / fabricated citations | 1 / 0 | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 |
    | mapping runtime (3 docs) | 47.6 min | 54.1 min | 44.2 min | 45.0 min | 45.2 min | 46.9 min | 46.4 min |

    Procurement and finance: 0 avoidable on three consecutive runs (`_p40d`, `_p40e` on one code, `_p40f` after two review fixes). HarbourLink: near-deterministic after stable chunk refs and tie order (1 of 89 slots differs between `_p40d` and `_p40e`), not clean: off-topic commentary picks (key messages 2-3, insights 1-3, opportunity), the supply-continuity card, Slide 3 cards, decision row 1, cover subtitle.

  - **Gate (passage-assignment code, final):** ruff check and format clean (242 files); `alembic check`: no new upgrade operations; `pytest tests/unit tests/integration tests/security`: 2873 passed; bench: 1 passed, fabricated citations 0, populated-but-wrong 0, field accuracy 0.92 (the `finance_statement` and `multilingual` transaction tables `partial` instead of `populated`: the same two in a control run of `335563f`, so not from this change; `procurement_review` `score_3`, wrong before the table-header fix, is right); `/ecc:quality-gate` exit 0 on 11 Python files; code review (ecc code-reviewer: 0 critical/high, 4 medium fixed TDD); `/ponytail-review`: 1 should-fix fixed TDD (a pipe block with no `| --- |` separator row gets no header).
  - **HarbourLink fast probes after `_a7`** (slides 3, 8, 9 only; avoidable (wrong) on those slides): `_a7` 7 (4); `_b1s` 6 (6) (header on every table row: the compliance action took owner/due cells); `_b2s` 6 (4) with the header for numeric rows only (fixed: decision row 2, supply-continuity description, `value_2`; still wrong: decision row 1 takes the intro sentence, `value_3` the AED 55.3m denominator, `key_message_3`, the supply-continuity mitigation via the fallback path). 0 fabricated citations.
  - **Live E2E, passage assignment** (same model and gold; `_a5`-`_a7` on successive code; the table-header fix and the last prompt rules came after `_a7` and were checked only on the bench and two HarbourLink slide probes):

    | | `_p40f` (before) | `_a5` | `_a6` | `_a7` |
    |---|---|---|---|---|
    | HarbourLink | 20 (11) | 14 (11) | 17 (7) | 13 (5) |
    | procurement PDF | 0 (0) | 3 (2) | 1 (1) | 1 (1) |
    | finance | 0 (0) | 0 (0) | 0 (0) | 0 (0) |
    | conflicts / fabricated citations | 0 / 0 | 0 / 1 | 0 / 0 | 0 / 0 |
    | mapping runtime (3 docs) | 46.4 min | 70.5 min | 61.0 min | 58.5 min |

    `_a5` ran before the original-chunk re-check: its one fabricated citation was a quote spanning two merged passages of one chunk, which `_a6`/`_a7` reject. Fixed in `_a7` against `_p40f`: Slide 3 `Value 1` and `Value 4`, insights 1-3, key messages 2-3, `opportunity`, cover subtitle, the compliance risk description, the decisions summary and the cost-savings KPI status. Regressed: decision row 2 and the single-source description (wrong), upcoming award 3 (missing; the model judges the January item outside "next 90 days"), procurement `key_message_3` (a commentary pick off the gold topic). Not clean (exit gate not met): HarbourLink 13 (decision rows 1-2 both take the depot item, `value_3` takes the AED 55.3m base, the supply-continuity description takes the card's action and its mitigation is missing, the single-source description takes a heading line, upcoming award 3, the pipeline evaluation count and the scorecard period missing, `value_2` and the compliance mitigation `partial`); procurement 1. Runtime +12 min (one bounded-think assignment call per repeated set, plus fallbacks); Phase 2 (speed) not started.

  - **Phase 39, iterations 4+ (accuracy loop, qwen3 14B only; Qwen3-14B-4bit on `mlx_lm`, the same model as Ollama `qwen3:14b`, for every call):**
    - `IR_BUILDER_VERSION` 15: `is_period_peak`: an un-numbered "Period/Day with highest inflow/outflow" (period word in label or id, not context; month/week stay extractive) is derived: `group_sum` by the table's first date column (`derived.first_dated`, `by_date`), rank 1; no date column fails closed `group_ambiguous`.
    - `IR_BUILDER_VERSION` 16: `is_top_category` / `_top_category_op`: an un-numbered "Highest spending / Most frequent category" is derived as rank-1 `group_sum` / `group_count`.
    - `_page_carry_note` (`page_carry_balance`): an opening slot rejects a carried/brought-forward page balance when the same document labels a different opening/previous balance by words.
    - `_sibling_values` (`sibling_value`): two entity slots of one unit with the same value: the one whose label names an institution keeps it.
    - `_derived`: a dropped one-group `where` keeps the result `populated` when the names fix the op and the template does not name that group.
    - `_check_slot_roles`: grid rows sharing a value skip the check when the evidence states it once per row (`_stated_times`, now also dates); card figures grouped by `_figure_key`; label phrases of 3-8 words grouped per unit; `slot_role_rejected` log event.
    - `_stale_marked`: the stale marker must sit in the quote's own clause, within 12 words before it.
    - `_prose` off for `date_period`/`entity_name`; `value_not_in_quote`; a `date_period` over 8 words or `entity_name` over 12 is `slot_type_mismatch`.
    - Quote-first output: `LLMCandidate`/`LLMRow`/`LLMRecord` list `quotes` before `value`; prompts updated; topic-scope and current-period negative rules.
    - Opening unit pins the first 3 chunks (`Retriever.opening`, `n=3`).
    - Stable short chunk refs in mapping prompts (`c<index>`, `d<k>c<index>`; `chunk_refs`, `find_hit`; a UUID is still accepted); hits sorted by (-score, document order, `chunk_index`) before truncation.
    - `field_query` drops template shape names from `section_path` (`_query_path`).
    - `_shared_figures`/`_figure` treat a date or month/quarter-year as no figure (`_period`); a card caption holding a percent, decimal or currency amount is `caption_figure`.
    - Gold files gain a `by_design` key for slots whose `partial` status is the guardrail-correct outcome, scored apart.
    - Measured and rejected (DECISIONS ADR-020): BGE reranker stays off; per-slot `top_k` not reduced; embedding topic verifier rejected; slot queries drop shape names.
    - Passage assignment (`engine._assigned_rows`, `passage_assign.md`; system-design § 7.11): one call per repeated card or list set matches rows to source passages 1-to-1 before extraction; contested passages go to no row; assigned rows are extracted from their passages only; `passage_taken` guard demotes a quote taken from another row's passage; logs `passages_assigned`, `passage_taken`.
    - Passage-assignment follow-ups: a merged passage quote is re-checked against the original chunk (`quote_not_in_chunk`); an assigned row's missing cells re-map the whole row by the normal path; a verbatim `free_text` cell from the row's own passages is `populated`; a lone-row records reply under a foreign `n` is that row; free-text list sets take prose sentences only.
    - `docling_parser._clean` keeps soft line breaks (a DOCX space-aligned plain-text table was one line; both PDFs chunk byte-identically); headings and table cells stay one line (`_one_line`).
    - Prompts: `table_align.md` (a savings measure may be reported as benefits, avoided cost or value delivered); `slot_records.md` (a multi-part label takes the sentence with the details, never one that only introduces the item; a description slot takes the problem, an action slot what will be done, never swapped); `passage_assign.md` (two open-slot rows never take the same item; no passage that states only a base or denominator).
    - Table-row passages of a numeric row carry their table's header line (`_with_header`); evidence of an assigned row is stored as the chunk's own located spans. Cause: the bench `score_3` took the technical score 74 for the total 71 from a bare row; the first header fix stored header+row as one quote (6 bench fabricated citations) until the spans were stored.
    - `_period_span`: a long `date_period` value with a period cue word narrows to its one period expression.
    - `_record_results`: a text cell whose value joins several table cells (` | `) is `missing` (`slot_rule`), never `populated` (an action slot took the row's owner and due-date cells). Live probe (HarbourLink slides 3, 8, 9): the slip is rejected, but the retry took another wrong sentence for that slot, so the miss is not closed; `value_4` went from wrong to `partial`. Cause of the retry's wrong sentence: the row's own passages left the action cell empty, so the gap took the old path (full retrieval), whose record quote is one paragraph inside no single passage, so `_passage_taken` (quote ⊆ passage) never saw that the value was card 3's sentence. `_passage_taken` now also tests a text slot's value; slide 8 live probe: the borrowed sentence is `missing` (`passage_taken`), but the card's description still holds its action sentence (the description passage was never assigned), so the card is not correct. Correction from the traced probe: the thinking retry had already moved the sentence to the action slot, and `_escalated_group` discarded it because it filled no more cells (1 vs 1). A retry that fills as many cells and moves a value of one row into that row's rejected cell is now kept (`_value_moved`), and `_passage_taken` also demotes a value that swallows another row's passage. Slide 8 gold (`score39`): `_c2` 3 wrong / 4 avoidable, now 1 wrong / 3 avoidable (card 1 action correct, its description `missing`, card 3 description still wrong); 0 fabricated, 20 LLM calls unchanged. Three-document run `_i3` against `_c2` (correct / wrong / missing / avoidable partial): HarbourLink 65/5/5/1 → 66/3/6/1, procurement 74/2/0/0 → 75/1/0/0, finance 100/0/0/0 → 100/0/0/0; 0 conflicts and 0 fabricated citations; 243 → 248 LLM calls, 3409 → 3624 s. None of the new branches fired on procurement or finance, so their differences (including the procurement gain and one synthesis slot going `missing`) are run-to-run variance. The exit gate is not met. Next iteration (upcoming-award row 3): the row check drops the row for its status cell ("RFx/sample review" against a sibling heading "RFx"); a prompt rule did not fix the live input and was withdrawn, see ADR-022. Final run `_n3` after figure-card candidates, whole bullets and the caption rule: HarbourLink 66/2/6/1, procurement 76/0/0/0, finance 100/0/0/0, 0 conflicts, 0 fabricated citations, 248 LLM calls, 3614 s. The 9 open HarbourLink slots are validation policy (upcoming-award row 3, one `partial`) or model choice and retrieval; the exit gate is not met. `_side_cell` is not applied to record cells (a title cell is a short cell too).
    - Browser test of the custom UI (`frontend/e2e/`). It found the UI going blank on every sent message in current Chrome: a smooth `scrollIntoView` returns a Promise, which React called as the effect cleanup (`ChatView.tsx`, fixed). Ingestion-heading, row-check and card-status changes were measured and rejected (ADR-022); accuracy stays at run `_n3`.
    - Reproducibility (ADR-023). BM25 IDF is now computed over the search filter: collection-wide IDF let indexing order change results (60 of 297 slots). Final code on the normal server (`_u3`, stricter date matching in the scorer): HarbourLink 66/2/6/1, procurement 76/0/0/0, finance 98/1/1/0; with the server cache flushed (`_u1`, `_u2`, opposite orders, 297/297 identical): 63/2/10/0, 76/0/0/0, 100/0/0/0. 0 conflicts, 0 fabricated citations. The exit gate is not met.
    - Open WebUI browser test (synthetic source, procurement template): the full workflow passed; the first deck held six wrong figures (another measure's amounts in KPI rows and a headline tile, a target shown as the actual), now `missing` (`_borrowed_figures`, `_target_as_figure`; replay over 156 saved runs changes only 2 values, both wrong before). Labels in parentheses rendered as maths (`md()`). Open: a lower-is-better status computed as "On track" (`partial`, no direction stated in the source), one upcoming-award row `missing`.

  - **Known limits:** remaining `missing` slots the sources do not state: the agenda and executive-summary framing, the price-inflation risk row (the word appears nowhere in the procurement source), risk levels and the evaluation-stage count, the three tile captions, `number_of_periods`, the finance commentary/trend slots (no trend is stated; synthesis never computes a figure). Model-side: `value_3` takes 3.84 instead of 82.4% (`partial`), key messages 2/3 and finance key findings vary per run. Unexplained, not fixed: the finance `debit_date_3/4` fail verification in every run since Phase 37 while their amounts and descriptions are `populated` (no reason code is logged for a failure that does not escalate); the risk-level escalations' bounded-think replies were invalid JSON in iteration 1 (4 replies; raw text is not logged by policy).

## Phase 39: Accuracy Loop on Three Live Documents (Card Captions, Keyed Tables, Rated Cards, Template Provenance)

Cause: the user's accuracy-then-speed request on the three test documents (HarbourLink procurement `.docx`, Q3 procurement `.pdf`, finance statement `.pdf`). A baseline E2E of `133ca00`, scored slot by slot against reviewed gold files (`data/parser_eval/gold_*.json`, local), had 81 avoidable slots (wrong, missing, conflict, or a right value only `partial`), 24 of them wrong values: the KPI cards (`Value 1..3` all 3.84), the KPI table (maverick copying cost savings, target = actual), the risk register (levels stated only as "red/high"/"amber/medium" in one heat-map sentence, three rows holding another risk's text), a stale cover-page label, and a summary reversing a balance's direction.

- **Entry:** Phase 38 complete (`133ca00`).
- **Plan / done:** `ir_builder._caption_context` (`IR_BUILDER_VERSION` 14); keyed table rows as one-row record groups with row-label context and sibling rows (`_keyed_table_rows`, `row_label`, `table_row_headings`); one source row cited by two template rows `partial`; a computed status cell never demotes its row; table alignment (`_aligned_table`, `table_align.md`); rated cards (`_rated_cards`, `rating_align.md`); whole-word short cells; `stale_marked`; superseded-value prompt rules; title rule (`slot_values.md`); `_names_ranking` heading/first-word rule; `contradicts_direction`; `template` provenance (`template_agenda`, `template_captions`; user decision); captioned card values mapped alone when their record misses; record-cell reason codes; `STRUCTURED_THINK_TOKENS` 1024. Details: system-design § 7.11, DECISIONS ADR-019 Phase 39 note.
- **Skipped, by decision:** pgvector/tsvector retrieval in Postgres (Qdrant hybrid dense + BM25 with RRF exists, ADR-011; guardrail 1); thinking on every first-pass records call and one records call per risk card set (both worse live); parallel slot extraction (measured on `mlx_lm.server`: two concurrent ~4k-token prompts 12.5 s vs 13.3 s sequential, prefill-bound).
- **Exit:** failing tests first; `uv run ruff check .`, `uv run ruff format --check .`, `uv run alembic check`; `uv run pytest tests/unit tests/integration tests/security`; `uv run pytest tests/eval/bench -m eval -s`; `/ponytail-review`, `/ecc:code-review`, `/ecc:quality-gate`; live E2E of all three documents scored against the gold files (`data/parser_eval/scripts/score39.py`); Phase 1 (accuracy) clean, then Phase 2 (speed) with no accuracy regression.
- **Status:** **Closed with known limits (user decision, 2026-12-08). The exit gate is not met:** accuracy was not clean in two consecutive runs.
  - **Final numbers** (correct / wrong / missing / avoidable partial; `_v1`, identical to `_u3` in all 297 slots): HarbourLink 66/2/6/1, procurement 76/0/0/0, finance 98/1/1/0 (plus 2 partial by design); 0 conflicts, 0 fabricated citations; 249 LLM calls, 3425 s. Eval bench: 23/25 fields, populated-but-wrong 0, fabricated 0. Gate: 2973 passed; ruff, format, `alembic check`, `/ecc:quality-gate` clean; 4 Playwright tests; code review and `/ponytail-review` findings fixed.
  - **Known limits, accuracy:** HarbourLink upcoming-award row 3 (3 slots, the row check rejects it); two risk descriptions and key message 3 (model passage choice); the compliance action `partial`; the supplier scorecard period; the sourcing "Evaluation" count; finance statement start/end dates (depends on the model server's request history, ADR-023); a lower-is-better measure with no stated direction computes "On track" (`partial`); a table question whose answer quotes several rows is refused.
  - **Known limits, operation:** a crash or restart re-runs a mapping job from the start; one worker, so a small upload waits behind a long job (ADR-010); a lone PowerPoint is taken as the template unasked; `mapping/engine.py` holds the post-checks together with the model calls (split when next changed).
  - **History:** the iterations below.
  - **Earlier status** (`_c2`: finance clean, procurement 2 and HarbourLink 11 avoidable, 0 fabricated citations; speed work: check memo kept, prompt compression and the 768 think cap reverted, see ADR-021).
  - **Gate (iteration 3 code):** ruff check and format clean; `alembic check`: no new upgrade operations; `pytest tests/unit tests/integration tests/security`: 2740 passed; bench: 1 passed, field accuracy 1.0, populated-but-wrong 0.0, fabricated citations 0 (Phases 34-38: 0.92); `/ecc:quality-gate`: exit 0 on 18 Python files; `/ponytail-review` (2 must/should-fix, fixed TDD: a keyed-table KeyError fallback, one header given to two columns read by neither); `/ecc:code-review` (code-reviewer agent: 0 critical/high, 5 medium fixed TDD: a RAG colour matched any cell, `stale_marked` on prose, magnitude suffixes in `contradicts_direction`, whole-word phrase in `_rated_level`, evidence-free `partial` only for `template`).
  - **Live E2E** (MLX Qwen3-14B-4bit; avoidable slots against gold; template-label slots counted apart):

    | | baseline `133ca00` | iteration 1 | iteration 2 | iteration 3 (fresh IR v14 build) |
    |---|---|---|---|---|
    | HarbourLink avoidable (wrong) | 52 (20) | 32 (11) | 24 (5) | 16 (9) |
    | procurement PDF avoidable (wrong) | 11 (0) | 10 (0) | 4 (0) | 4 (0) |
    | finance avoidable (wrong) | 18 (4) | 18 (4) | 17 (4) | 21 (4) |
    | total avoidable (wrong) | 81 (24) | 60 (15) | 45 (9) | 41 (13) |
    | mapping runtime (3 docs) | 50.8 min | 48.5 min | 47.5 min | 47.6 min |
    | stored quotes not in the chunk text | 0 | 0 | 0 | 0 |

  - **Open (Phase 1 not clean):** run-to-run variance on the HarbourLink cover slide, the supplier scorecard period (stale `Q2 2026` label quoted without a marker word), the Slide 3 `Value 1/3` and the supply-continuity risk text (the model prefers the diagnostics paragraph over the inverter-cover one); off-topic Slide 4 insights (supplier sentences on the spend slide); finance `period_with_highest_inflow/outflow` (a computed daily maximum mapped extractively), `account_name` (bank name), `opening_balance_3` (a brought-forward balance); finance category breakdown `partial` by design (one whole-cell group label); upcoming-award prose rows `partial` (Phase 37 prose fallback cap).

---

## Phase 40: Speed optimization (measured, no speed-up adopted)

Cause: the user's request to shorten the end-to-end run on the three test documents without losing Phase 39 accuracy.

- **Entry:** Phase 39 closed (`645a078`).
- **Done:** stage profile; two candidate speed-ups run on the live benchmark and rejected (ADR-024); browser tests for the waiting state, the template picker and uncaught page errors (`frontend/e2e/generate.spec.ts`).
- **Status:** **No speed-up. The speed goal is not met, and the Phase 39 scores do not reproduce, also after a model-server restart** (ADR-024). Awaiting the user's decision.
  - **Gate:** ruff check and format clean; `alembic check`: no new upgrade operations; `pytest tests/unit tests/integration tests/security`: 2973 passed; bench 23/25 fields, populated-but-wrong 0, fabricated 0; Playwright 7 passed.
  - **Live runs** (correct / wrong / missing / avoidable partial, `score39.py ... strict`; 0 fabricated citations and 0 conflicts in every run):

    | | `_v1` (Phase 39 close) | `_y1` same code, old server | `_z1` same code, restarted server | `_x1` both candidates, old server |
    |---|---|---|---|---|
    | HarbourLink | 66/2/6/1 | 61/10/3/2 | 64/4/5/2 | 56/13/5/2 |
    | procurement | 76/0/0/0 | 75/0/0/1 | 75/0/0/1 | 76/0/0/0 |
    | finance (plus 2 partial by design) | 98/1/1/0 | 97/1/2/0 | 98/0/2/0 | 94/2/2/1 |
    | LLM calls | 249 | 234 | 249 | 252 |
    | mapping seconds | 3425 | 3274 | 3588 | 4515 |

  - **Browser (Chrome, throwaway backend):** upload, template pick, progress and finished deck worked, no console errors. Open: at a 574 px wide window the message box collapses and Send is clipped.

---

## Phase 41: UI reliability and comparable runs

Cause: the six-scout audit after Phase 40. The user approved three items. No call-count reduction was found that keeps recall, so no mapping code changes.

- **Entry:** Phase 40 measured (ADR-024).
- **Done:**
  - Narrow screens: below 768 px the sidebar stacks above the chat and the input row wraps; the template table scrolls sideways.
  - A reload during a job no longer leaves Send disabled; a stream that ends early and a re-render that outlasts the 120 s wait are reported.
  - The download card signs a new link on each click and replaces the expiring link in the reply text.
  - Pinned model-server command and a cold-cache replay check (ADR-025); stale README lines.
- **Open:** a reload still loses the job's result in that chat, and a reload during ingestion or template analysis stops before mapping starts (server work, not planned); replay after a server restart not run; HarbourLink slide 8 description slot (Phase 39).
- **Status:** gate passed. ruff check and format clean; `alembic check`: no new upgrade operations; `pytest tests/unit tests/integration tests/security`: 2973 passed; Playwright 16 passed (includes one live generation and download); ECC quality gate clean. Checked in Chrome at 574 px and 406 px. The live accuracy benchmark was not run: no `src/` change.

## Phase 42: UI reliability and model-server experiments

Cause: the user's request for speed, replay determinism and UI improvements.

- **Entry:** Phase 41 (4cd70dd).
- **Done (frontend only, no `src/` change):**
  - A finished deck stays visible when reading it fails.
  - After a reload or lost stream the UI looks for the deck for up to an hour and shows it (not in chats that have a conflict card or re-render).
  - A chosen template that fails to upload sends no chat and keeps the draft.
  - A template scan the server forgot stops showing as scanning.
  - One upload per click.
  - Enter during IME composition does not send.
  - The status line is announced and no longer scrolls the chat.
  - The template file input is reachable by keyboard.
  - Escape closes settings once a token is saved.
- **Measured and not adopted:** see ADR-026. No speed-up.
- **Open:** a reload during ingestion or template analysis still stops before mapping starts; HarbourLink slide 8 description slot (Phase 39).
- **Status:** gate: ruff check and format clean; `alembic check`: no new upgrade operations; `pytest tests/unit tests/integration tests/security`: 2973 passed; Playwright 31 passed (30 with a faked or no model plus 1 live generation and download); ECC quality gate clean. Chrome: reload during a live mapping, deck appeared 11 s later, download correct, no console errors. Not pushed or merged; awaiting the user.
