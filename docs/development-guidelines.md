# Development Guidelines

Rules for code under `src/doc_intel/`. Module responsibilities: [system-design.md § 1](system-design.md#1-module-breakdown-srcdoc_intel). Names: [data-model.md](data-model.md), [api-specification.md](api-specification.md).

## 1. Repository layout

```
.
├── CLAUDE.md  README.md  pyproject.toml  uv.lock  .python-version  alembic.ini
├── docker-compose.yml  .env.example  .gitignore
├── docs/                         # source of truth (this folder)
├── migrations/                   # Alembic
├── integrations/openwebui/doc_intel_pipe.py
├── src/doc_intel/
│   ├── core/ db/ storage/ ingestion/ embeddings/ vector/ llm/
│   ├── templates/ mapping/ writers/ chat/ jobs/ api/v1/
│   ├── main.py
│   └── cli.py                    # template library CLI (seed/list/show/remove)
├── tests/{unit,integration,security,eval,fixtures}/
└── data/                         # git-ignored: storage/ (DB/vector/UI data are Docker named volumes)
```

## 2. Tooling

- Python **3.12**, managed by `uv`:
  - `uv sync`, `uv run …`, `uv add <pkg>`;
  - never edit `uv.lock` by hand;
  - never `pip install`.
- Lint/format: `uv run ruff check .` and `uv run ruff format .`. Ruff rule sets: `E,F,I,B,UP,S,ASYNC,RUF`, line length 100.
- Run the API: `uv run uvicorn doc_intel.main:app --host 127.0.0.1 --port 8000 --no-access-log --timeout-graceful-shutdown 5`.
- Infra: `docker compose up -d` (Open WebUI, Postgres, Qdrant). Ollama runs natively (`ollama serve`).
- Dependencies: don't add a package for something a few lines or the stdlib can do. Every new dependency is mentioned in the PR description.

## 3. Typing & Pydantic v2

- Full type hints on all public functions. Use `X | None`, `list[str]`, `from __future__ import annotations` is not needed on 3.12.
- Pydantic v2 models for every API body, every JSONB payload (`AnchorMap`, `TemplateIR`, `FieldMappingResult`, `EditOp`), and every LLM structured output. Use `model_config = ConfigDict(extra="forbid")` on anything from outside (requests, LLM output).
- Cross-field invariants (e.g. `populated` ⇒ evidence) are `@model_validator(mode="after")`, never ad-hoc checks in callers.
- IDs are `uuid.UUID` in code, strings in JSON.
- No `Any` in signatures without a one-line reason comment.

## 4. Async conventions

- FastAPI handlers, DB (SQLAlchemy 2.0 async + `asyncpg`), Qdrant (`AsyncQdrantClient`), and HTTP (`httpx.AsyncClient`) are async.
- CPU/GPU-bound work (Docling, chunk tokenizing, reranker, writers) runs via `await asyncio.to_thread(...)`; embeddings are async HTTP calls to Ollama. Never call it directly in the event loop.
- One `httpx.AsyncClient`, DB engine, and Qdrant client per process, created in `main.py` lifespan and injected through dependencies.
- No fire-and-forget `asyncio.create_task` outside `jobs/worker.py`. Long work goes into `jobs`.
- **One transaction per request.**
  - Routes take `Depends(get_session, scope="function")`: it commits when the handler returns, before the response is sent, and rolls back if the handler raises.
  - `db/repo.py` functions `flush()` and never `commit()`, so multi-row writes (e.g. `documents` + `jobs`) are atomic.

## 5. Tenancy in code

- `TenantContext(user_id, project_id)` is built once per request by a dependency, after the project lookup that returns 404 for non-owners.
- Every repository function and every `qdrant_store` function takes `ctx: TenantContext` as its first argument and filters on both keys. There are no `get_by_id(id)` variants without `ctx`. The only exception is `artifacts` lookup in the signed download, which verifies the HMAC against the row's `user_id` before returning anything.
- Never import `qdrant_client` outside `vector/qdrant_store.py` (enforced by a test that greps imports).

## 6. Error handling

- Raise `AppError(code, http_status, message)` subclasses (`NotFound`, `Unauthorized`, `ValidationFailed`, `Conflict`, `PayloadTooLarge`, `UnsupportedMediaType`, `UpstreamUnavailable`). One exception handler renders the error envelope from [api-specification.md](api-specification.md#errors).
- Catch only what you can handle. In job handlers, any exception marks the job `failed` with an `error_code` and a safe `error_message`, then re-raises to the worker's logger. Never swallow silently.
- Field-level LLM failures in mapping become `missing` (`llm_error`). They never fail the run (system-design § 7).
- Never put document text, quotes, prompts, or filenames into exception messages that reach logs or responses.
- Engines are created with `hide_parameters=True` (`db/session.py` `make_engine`), so DB errors never carry bound values.
- `RequestIdMiddleware` turns unhandled errors into the 500 envelope and logs only `error_type`. It doesn't re-raise, so the server never prints the traceback.

## 7. Structured logging

- `structlog` with JSON output to stdout. Every line carries `event`, `level`, `ts`, and, when known, `request_id`, `user_id`, `project_id`, `document_id`, `job_id`, `mapping_run_id`.
- **Allowed:** ids, counts, durations (`duration_ms`), statuses, error codes, model names.
- **Forbidden:** document text, chunk text, quotes, prompts, LLM completions, filenames, file bytes, secrets, auth headers. A redaction processor drops any key in `{"text", "quote", "prompt", "completion", "content", "filename", "authorization"}`. A test asserts this.
- LLM calls log `model`, `prompt_tokens`, `completion_tokens`, `duration_ms` only.

## 8. Configuration (`.env`, read by `core/config.py` `Settings` via pydantic-settings)

`Settings` declares only the variables the code reads so far. Each phase adds its own fields and `.env.example` entries, using the names below.

| Variable | Default | Purpose |
|---|---|---|
| `DATABASE_URL` | `postgresql+asyncpg://doc_intel:doc_intel@127.0.0.1:5432/doc_intel` | app DB |
| `QDRANT_URL` | `http://127.0.0.1:6333` | |
| `QDRANT_API_KEY` | empty (no auth) | also read by Docker Compose as Qdrant's `QDRANT__SERVICE__API_KEY`; set it so only the backend can read vectors (Open WebUI shares the Docker network). Changing it recreates the Qdrant container on the next `docker compose up -d`; data stays in the volume |
| `QDRANT_COLLECTION` | `doc_chunks` | tests set `doc_chunks_test` |
| `STORAGE_ROOT` | `./data/storage` | `LocalStorage` root |
| `TEMPLATES_DIR` | `templates` | library source of truth (ADR-017): its `.pptx`/`.docx`/`.xlsx` files are synced into the library at startup and on `POST /v1/templates/sync`; UI uploads are saved here. A missing folder disables the sync (nothing is pruned). Tests point it at a path that does not exist |
| `PIPE_SHARED_SECRET` | — (required, ≥ 32 chars) | bearer secret shared with the Pipe |
| `SIGNING_SECRET` | — (required, ≥ 32 chars) | HMAC key for download URLs |
| `SIGNED_URL_TTL_S` | `900` | |
| `PUBLIC_BASE_URL` | `http://127.0.0.1:8000` | prefix for `download_url` |
| `LLM_PROVIDER` | `ollama` | `ollama` \| `openai_compat` (any OpenAI-compatible `/v1` server, e.g. `mlx_lm.server`, LM Studio, vLLM); `anthropic` planned (ADR-005) |
| `LLM_BASE_URL` | `http://127.0.0.1:11434` | `ollama`: the native API root (not `/v1`); `openai_compat`: the `/v1` root (`http://127.0.0.1:8080/v1` for `mlx_lm.server`, started with the pinned command in `.env.example` so a restart cannot upgrade a library; `--prompt-cache-size 0` makes the same input give the same output at a measured cost in speed and accuracy, see ADR-023) |
| `LLM_MODEL` | `qwen3:14b` | low-RAM fallback `qwen3:4b` |
| `LLM_API_KEY` | empty | bearer key for `openai_compat` (empty = no header); never logged |
| `LLM_NUM_CTX` | `32768` | Context window. `ollama` sends it as `num_ctx`; `openai_compat` does not send it, so set it to the server's context. Field-extraction prompts take up to `max(6144, LLM_NUM_CTX // 2)` tokens (6 retrieved chunks at 8192, 26 at 32768, system-design § 7); IR and Q&A prompts stay sized for 8k; the rest goes to reasoning and the reply. Any value >= 8192 works |
| `LLM_TIMEOUT_SECONDS` | `120` | per LLM request; covers a cold model load |
| `LLM_ENABLE_THINKING` | `false` | Ollama `think`; `openai_compat`: `chat_template_kwargs.enable_thinking` (sent only with `LLM_CHAT_TEMPLATE_KWARGS=true`), reply cap `max_tokens`. Off by default: at temperature 0, `qwen3:14b` reasoning looped on one eval field (22k tokens, 20 min, no answer). With it on, `num_predict` is the window minus `prompt_tokens(LLM_NUM_CTX) = max(6144, LLM_NUM_CTX // 2)` (at least 4096; off: 4096). Reasoning comes back apart from the reply, and a leading `<think>` block is stripped either way |
| `LLM_CHAT_TEMPLATE_KWARGS` | `false` | `openai_compat` only: send `chat_template_kwargs: {"enable_thinking": LLM_ENABLE_THINKING}`. Set `true` for `mlx_lm.server`, LM Studio or vLLM serving Qwen3 (it reasons by default otherwise); leave `false` for servers that reject unknown fields |
| `LLM_HYBRID_THINKING` | `false` | `openai_compat` only (ignored by Ollama and when `LLM_ENABLE_THINKING=true`): the reasoning-heavy calls (`extract_rows`, and `extract_records` for a group of two or more rows) stream with thinking on, capped at `LLM_THINKING_BUDGET_TOKENS` reasoning tokens; every other call runs with thinking off. Past the budget the stream is closed and one non-streaming second pass runs with thinking off, the partial reasoning appended to the last user turn. The second pass never thinks again, so it cannot loop |
| `LLM_THINKING_BUDGET_TOKENS` | `160` | Reasoning tokens a hybrid call may spend (one stream event counts as one token); also added to `max_tokens` of the streamed call and sent as `thinking_budget` with `LLM_CHAT_TEMPLATE_KWARGS=true` (`mlx_lm` 0.32.2 ignores it, other servers may honour it). Minimum 1 |
| `THINK_ON_ESCALATION` | `true` | Mapping (`map_field`, and the slots `map_batch` resolved from its own reply): a slot whose first, non-thinking pass is a `conflict`, `missing(evidence_failed_verification)`, or `missing(not_found_by_llm)` with a retrieved chunk scoring at least `THINK_ESCALATION_SCORE_THRESHOLD` gets exactly one more `extract` with `think=True` and `think_budget=THINK_ESCALATION_MAX_TOKENS`, on any provider. `populated` and `partial` never escalate. Row groups (tables, charts, records) get one escalated structured call for a conflict, a verification failure, or with a chunk at the threshold an empty group or a column empty in every filled row; it is kept only if it fills more cells. A `missing` reply, an escalated list over its length limits or an `LLMError` keeps the first result. A verification failure is retried with its reply and the verifier's reasons, over the cited chunks and their neighbors. Logs `think_escalation` (`slot_id`, `reason` = conflict, verification_failed, high_score_miss or missing_column, `before_status`, `after_status`, `elapsed_ms`); the reason codes are logged as `verification_rejected` (`slot_id`, `codes`) |
| `THINK_ESCALATION_MAX_TOKENS` | `2048` | Reasoning tokens of an escalated call, clamped to 512..4096. Added on top of the reply cap: Ollama `num_predict` = reply cap + budget (Ollama cannot cut reasoning, the two share the cap); `openai_compat` streams with `max_tokens` = reply cap + budget and cuts reasoning at the budget like `LLM_HYBRID_THINKING` |
| `THINK_ESCALATION_SCORE_THRESHOLD` | `0.65` | `Hit.score` (RRF fusion, or the reranker's 0..1 when enabled) a retrieved chunk needs for a `not_found_by_llm` miss to escalate |
| `THINK_ESCALATION_MAX_FUTILE` | `4` | Circuit breaker (Phase 36): after this many escalations in a row of one mapping run changed no status, the run's later escalations are skipped (`think_escalation_skipped`, `gate=circuit_open`); `0` never opens it. Structured slots (figures, levels, labels, charts, tables) skip a `verification_failed` escalation whose only code is `quote_not_in_chunk` and think within 512 tokens (system-design § 7) |
| `LOG_REJECTED_QUOTES` | `false` | Local debugging only: `verification_rejected` then also logs the rejected quote (120 characters) and a snippet of its cited chunk (160). This puts document text in the logs, the one exception to the logging rule; never enable it in a shared or production environment |
| `EMBEDDING_BASE_URL` | `http://localhost:11434` | Ollama |
| `EMBEDDING_MODEL` | `qwen3-embedding:0.6b` | any Ollama embedding model; changing it needs a re-ingest |
| `EMBEDDING_DIMENSIONS` | `1024` | sent to Ollama (Matryoshka); must match the Qdrant collection |
| `CHUNK_TOKENIZER` | `Qwen/Qwen3-Embedding-0.6B` | Hugging Face tokenizer that sizes chunks |
| `RETRIEVAL_CONTEXT_TOKENS` | `4500` | Token budget (`CHUNK_TOKENIZER`, chunk headers included) of the chunks handed to the LLM per Q&A or mapping call, after near-duplicates are dropped; a batch's opening chunks claim it first, then scored hits, then 0.0-score neighbor chunks (set 3072 for faster local runs; the mapping eval loses a seeded conflict there). Minimum 512; the first chunk is always kept |
| `RERANKER_DEVICE` | `mps` | `mps` \| `cpu` |
| `RERANKER_ENABLED` | `false` | |
| `RERANKER_MODEL` | `BAAI/bge-reranker-v2-m3` | |
| `CHUNK_MAX_TOKENS` | `512` | |
| `MAX_UPLOAD_MB` | `100` | |
| `PARSE_MIN_CHARS_PER_PAGE` | `50` | PDF characters (element text plus table cells) per page under which a parse gets `low_text` |
| `PARSE_GARBLED_RATIO` | `0.01` | Share of characters matching the garble pattern above which a parse gets `garbled_text` |
| `JOB_CONCURRENCY` | `1` | `0` disables the in-process worker (tests set it, then drive jobs with `run_one`); max 1 on 24 GB |
| `MISSING_MARKER` | `[MISSING: {label}]` | |
| `CONFLICT_MARKER` | `[CONFLICT: See Chat Summary]` | |
| `LOG_LEVEL` | `INFO` | |

Docker Compose has its own variables in the same `.env`: `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`, `OPENWEBUI_IMAGE_TAG`, `QDRANT_IMAGE_TAG`, and it shares `QDRANT_API_KEY` with the backend. `Settings` fails fast at startup if a required variable is missing.

## 9. Prompts

- Prompts live in `src/doc_intel/llm/prompts/*.md`, loaded by name. No prompt strings inline in logic.
- Every prompt that consumes document text says: use only the provided chunks, copy quotes verbatim, return `not_found` instead of guessing.

## 10. Code style

- Smallest complete change (Ponytail). No speculative abstractions, options, or "for later" code.
- A known limit gets a comment: `# shortcut: <the limit>, <when to upgrade>`.
- Comments explain *why*, not *what*.
- No `pass`, `TODO`, `NotImplementedError`, or stub behind a passing test or a checked box.

## 11. Git hygiene

- Remote: `origin` = `https://github.com/napr0xen/crisis-management-ppt-generation.git`.
- **One branch per phase**, named `phase-<N>-<slug>` with the slug from the roadmap phase name: `phase-0-docs`, `phase-1-foundation`, `phase-2-ingestion`, `phase-3-embeddings-qdrant`, … through Phase 12.
- Conventional Commits (`feat:`, `fix:`, `docs:`, `test:`, `chore:`).
- **End of every phase**, only after `uv run pytest`, `uv run ruff check .`, `uv run ruff format --check .`, `/ponytail-review` and `/ecc:quality-gate` pass:
  1. mark the phase complete in `docs/implementation-roadmap.md`;
  2. commit the phase work on `phase-<N>-<slug>` and `git push origin phase-<N>-<slug>`;
  3. `git checkout main && git merge --ff-only phase-<N>-<slug> && git push origin main`.

  `main` always tracks the latest verified phase. Phase branches are never deleted, so every phase stays preserved on GitHub.
- Never commit `.env`, `data/`, `.venv/`, model weights, or real customer documents. Test fixtures are synthetic.
- Each commit keeps code and docs consistent. If a commit changes a name, it updates `docs/` too.
- Merge a phase only after its exit gate passes, with the command output in the PR description.
