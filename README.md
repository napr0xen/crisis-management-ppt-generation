# Document Intelligence & Template Mapping Platform

A local-first, domain-agnostic RAG and document-generation platform for PDF, DOCX, PPTX, XLSX, TXT, CSV, and Markdown sources. It provides grounded answers in Open WebUI or the custom web UI, and can fill PPTX, DOCX, and XLSX templates without rewriting their layout or styles.

> The repository name reflects the original crisis-management slide-deck use case. The platform itself is not domain-specific.

**Project status:** Phase 42 is the current work item. Phase 39-42 phase history, gates, live measurements, and open limitations are recorded in [docs/implementation-roadmap.md](docs/implementation-roadmap.md). Architecture decisions are in [docs/DECISIONS.md](docs/DECISIONS.md).

## What it does

- **Grounded Q&A:** retrieves source passages, asks the LLM to answer, and verifies returned quotes against the retrieved chunks before displaying them.
- **Template mapping:** builds a positional Anchor Map, extracts a Template IR, maps fields to evidence, computes supported aggregates in Python, and writes only mapped anchors in the original document.
- **Structured output:** supports text, lists, tables, cards, charts, keyed records, ratings, synthesized summaries, and derived totals, counts, rankings, category breakdowns, and status rules.
- **Template library:** reusable templates live in `templates/` and are synchronized into the library. The web UI and API can also upload and remove templates.
- **Conversational edits:** edits create a new mapping run and versioned artifact. Values explicitly set through chat must appear in the user's message.
- **Zero-fabrication defaults:** unverified values become missing or partial; a conflict preserves the candidates instead of choosing among them.

## How it works

```text
Open WebUI / React UI
          |
          v
  FastAPI pipe/API endpoints
          |
          +--> PostgreSQL 16: projects, documents, jobs, templates, mapping runs, artifacts
          +--> Qdrant: tenant-scoped dense vectors + local BM25 sparse vectors (RRF)
          +--> Local storage: immutable uploads, parsed JSON, template files, versioned artifacts
          |
          +--> Parse/chunk with Docling, RapidOCR, openpyxl, or native text parsers
          +--> Ollama or OpenAI-compatible LLM server
          +--> Python-derived aggregation and deterministic quote verification
          +--> Surgical PPTX/DOCX/XLSX writer
```

- Docker Compose runs Open WebUI, PostgreSQL, and Qdrant. 
- The FastAPI backend, parsing, embedding, and LLM workloads run on the host for Apple Silicon acceleration. 
- ℹ️ Every database row and vector is tenant-scoped by `user_id` + `project_id`.

## Target machine

#### The reference target is a MacBook Pro M5 Pro with 24 GB of unified memory:

- Cap Docker Desktop's VM memory at **3 GB**.
- The default Ollama model is `qwen3:14b` with `LLM_NUM_CTX=32768`.
- Use `qwen3:4b` for a lower-memory setup.
- Jobs run one at a time by default (`JOB_CONCURRENCY=1`).
- Start Ollama with `OLLAMA_NUM_PARALLEL=1` and `OLLAMA_KEEP_ALIVE=10m`.
- Apple Silicon can instead use `mlx_lm.server`; the pinned command and pinned versions are in [.env.example](.env.example).
- Dense embeddings stay in Ollama; sparse BM25 is computed locally. The reranker is optional and disabled by default.

See [docs/architecture.md](docs/architecture.md) for the memory budget and runtime topology.

## Quick start

```bash
cp .env.example .env
# Set POSTGRES_PASSWORD, PIPE_SHARED_SECRET, and SIGNING_SECRET.
# Generate secrets with:
# python3 -c "import secrets; print(secrets.token_urlsafe(32))"

docker compose up -d
uv sync
uv run alembic upgrade head
uv run uvicorn doc_intel.main:app --host 127.0.0.1 --port 8000 --no-access-log --timeout-graceful-shutdown 5

curl 127.0.0.1:8000/v1/health
```

Docker services listen on Open WebUI port `3000`, PostgreSQL port `5432`, and Qdrant port `6333`. PostgreSQL and Qdrant bind to localhost only.

The default LLM setup uses Ollama:

```bash
ollama pull qwen3:14b
ollama pull qwen3-embedding:0.6b
ollama serve
```

Run the test suites from the project root:

```bash
uv run ruff check .
uv run ruff format --check .
uv run pytest tests/unit tests/integration tests/security
```

## Custom web UI

Build the React UI and serve it from the FastAPI backend:

```bash
cd frontend
npm install
npm run build
```

Then open `http://127.0.0.1:8000`. The built UI serves at `/`; development mode uses `http://localhost:5173`.

```bash
cd frontend
npm run dev
```

The UI provides chat sessions, multi-file attachments, template selection, live job progress, download links, inline conflict resolution, and a template-library page with upload, scan status, and delete actions. Enter `PIPE_SHARED_SECRET` and a user ID under Settings; the browser keeps both in local storage.

## Open WebUI Pipe

The Pipe is the bridge between Open WebUI and the backend. Its implementation is [integrations/openwebui/doc_intel_pipe.py](integrations/openwebui/doc_intel_pipe.py).

1. Start Docker and the native API as described in Quick start.
2. Open `http://localhost:3000` and create a new function under **Admin Panel -> Functions**.
3. Paste the full Pipe file into the function and set its valves:
   - `BACKEND_URL = http://host.docker.internal:8000`
   - `PIPE_SHARED_SECRET` to the same `.env` value
   - `TIMEOUT_S = 1800`
4. In the Pipe model's capabilities, disable **File Context** and **Builtin Tools**. This prevents Open WebUI from injecting file text alongside the Pipe.
5. Start a chat, attach source documents and optionally a template, then request a fill or Q&A answer.

After a mapping run, the summary contains a signed, short-lived download URL. Download the artifact promptly after it is rendered.

## Template library

Place reusable PPTX, DOCX, or XLSX files in `templates/`. The backend synchronizes new or changed files at startup and on `POST /v1/templates/sync`.

The same library is available through the custom UI and HTTP API:

- `GET /v1/library/templates`
- `POST /v1/library/templates`
- `DELETE /v1/library/templates/{id}`
- `GET /v1/library/scans/{scan_id}`

The CLI remains available:

```bash
uv run python -m doc_intel.cli seed-template path/to/deck.pptx --name "Procurement Review" --description "Quarterly procurement status deck"
uv run python -m doc_intel.cli list-templates
uv run python -m doc_intel.cli show-template <id>
uv run python -m doc_intel.cli remove-template <id>
uv run python -m doc_intel.cli reset-library
```

Template extraction is cached. Sync re-extracts changed files and files extracted by an older IR-builder version; adopted copies keep the IR that was used when they were chosen.

## Mapping and verification behavior

- Template anchors are stable within the exact uploaded template file.
- PPTX, DOCX, and XLSX writers patch or modify only their mapped fields while preserving existing package parts and styles.
- Missing evidence is written as `[MISSING: ...]` and conflicts are written as `[CONFLICT: See Chat Summary]` unless configured otherwise.
- Quotes must come from tenant-scoped retrieved chunks and be verified against the source text.
- Derived values are computed from structured table rows in Python and cited per row; the LLM chooses bindings but not aggregate results.
- Table summary and carry-forward rows are excluded from derived totals when the parser can identify or the code can verify them.
- A synthesis or computed status is marked partial unless it is fully grounded.
- Chat edits use user-written values and create versioned outputs such as `_v2.pptx`.

## Documentation

| Document | Contents |
|---|---|
| [README.md](README.md) | project overview and setup |
| [docs/requirements.md](docs/requirements.md) | functional and non-functional requirements |
| [docs/architecture.md](docs/architecture.md) | runtime topology, retrieval, memory, and components |
| [docs/system-design.md](docs/system-design.md) | AnchorMap, TemplateIR, mapping state, derived fields, and writers |
| [docs/data-model.md](docs/data-model.md) | PostgreSQL, Qdrant, storage layout |
| [docs/api-specification.md](docs/api-specification.md) | endpoints, auth, SSE events, and schemas |
| [docs/implementation-roadmap.md](docs/implementation-roadmap.md) | phase status, gates, live runs, and open items |
| [docs/development-guidelines.md](docs/development-guidelines.md) | repository conventions and development commands |
| [docs/testing-strategy.md](docs/testing-strategy.md) | unit, integration, isolation, RAG, and template fidelity tests |
| [docs/DECISIONS.md](docs/DECISIONS.md) | accepted architecture decision records |

Contributor and agent rules are in [CLAUDE.md](CLAUDE.md).
