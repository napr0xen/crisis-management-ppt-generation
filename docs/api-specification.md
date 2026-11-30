# API Specification

**This file is the source of truth for every endpoint, header, and request/response shape.** Table and payload names come from [data-model.md](data-model.md).

- Base URL: `http://127.0.0.1:8000`. All routes are under `/v1`.
- From inside Docker (the Pipe) the base URL is `http://host.docker.internal:8000`.
- **CORS:** `http://localhost:5173` and `http://127.0.0.1:5173` (the custom UI's dev server) may call the API: methods `GET`, `POST`, `DELETE`, `OPTIONS`; headers `Authorization`, `Content-Type`, `X-OWUI-User-Id`, `X-OWUI-Chat-Id`, `X-Request-Id`; `X-Request-Id` is exposed. The CORS layer is outermost, so error responses carry the headers too. No other origin is allowed.
- **Static UI:** if `frontend/dist/index.html` exists when the app starts, the API serves it at `GET /` and the build's files under `/assets/`. Nothing else is mounted, so every other path (including an unknown `/v1/...` path) returns the JSON `404` envelope. There is no single-page fallback.

## Authentication & tenancy

| Header | Required on | Meaning |
|---|---|---|
| `Authorization: Bearer <PIPE_SHARED_SECRET>` | all routes except `GET /v1/health` and `GET /v1/artifacts/{artifact_id}/download` | constant-time compared; mismatch → `401` |
| `X-OWUI-User-Id` | same as above | Open WebUI user id; must match `^[A-Za-z0-9_-]{1,64}$`, else `422` |
| `X-OWUI-Chat-Id` | `/v1/pipe/*` only | Open WebUI chat id; must match `^[A-Za-z0-9_-]{1,64}$`, else `422 validation_error` ("Invalid X-OWUI-Chat-Id."); selects or creates the project |
| `X-Request-Id` | response (all) | echoed if sent, otherwise generated |

**Tenancy.**
- `user_id` comes from `X-OWUI-User-Id`; `project_id` comes from the path or the chat id.
- Any `{project_id}`, `{document_id}`, `{job_id}`, `{template_id}`, `{run_id}`, or `{artifact_id}` that doesn't belong to the caller returns **`404 not_found`**, never 403. That includes ids that exist for another user.

## Errors

```json
{"error": {"code": "not_found", "message": "Resource not found.", "request_id": "…"}}
```

| HTTP | `code` |
|---|---|
| 401 | `unauthorized` |
| 403 | `signature_invalid` (signed download only) |
| 404 | `not_found` |
| 405 | `method_not_allowed` |
| 409 | `conflict` (e.g. invalid state transition) |
| 410 | `link_expired` (signed download only) |
| 413 | `payload_too_large` |
| 415 | `unsupported_media_type` |
| 422 | `validation_error` |
| 500 | `internal` |
| 503 | `upstream_unavailable` (Postgres, Qdrant, or LLM down) |

Messages never contain document text.

## Common response models

`Document`:

```json
{
  "id": "uuid", "project_id": "uuid", "role": "source", "filename": "ops_report.pdf",
  "mime_type": "application/pdf", "size_bytes": 482113, "sha256": "…",
  "status": "indexed", "page_count": 12, "chunk_count": 41, "error_code": null,
  "quality": {"status": "needs_review", "warnings": ["low_text"]},
  "created_at": "2026-11-18T21:00:00Z"
}
```

`quality` is the parse-quality assessment (`status`: `success`, `needs_review`, `failed`; `warnings`: codes only, never document text), or `null` while the document is not yet parsed and for documents parsed before Phase 34. A failed `no_text` document carries `{"status": "failed", "warnings": ["no_text"]}`.

`Job`:

```json
{
  "id": "uuid", "project_id": "uuid", "kind": "ingest_document", "status": "running",
  "progress": {"stage": "embedding", "done": 12, "total": 41},
  "result": null, "error_code": null, "error_message": null,
  "created_at": "…", "started_at": "…", "finished_at": null
}
```

A finished `ingest_document` job's `result` is `{"chunk_count": 41, "page_count": 12, "quality": {"status": "needs_review", "warnings": ["empty_pages"]}}` (`quality.status`: `success`, `needs_review`; a parse with no text fails the job and the document with `error_code` `no_text`; codes in [data-model.md](data-model.md#parsed-document-parseddocument_idjson)).

`Artifact`:

```json
{
  "id": "uuid", "mapping_run_id": "uuid", "format": "pptx",
  "filename": "crisis_update_v2.pptx", "size_bytes": 912345,
  "download_url": "http://127.0.0.1:8000/v1/artifacts/{id}/download?exp=1763500000&sig=…",
  "created_at": "…"
}
```

Lists return `{"items": [...]}`, newest first, with `?limit=` (default 50, max 200). `shortcut: no cursor pagination, add when a project exceeds 200 items of one kind.`

---

## Health

### `GET /v1/health`

No auth. Returns `200` if the API is up, and reports each dependency.

```json
{"status": "ok", "postgres": "ok", "qdrant": "ok", "llm": "ok", "llm_provider": "ollama", "version": "0.1.0"}
```

- Each dependency is `"ok"` or `"unavailable"`.
- `status` is `"degraded"` if any dependency is not `"ok"`. The response code is still `200`, so the Pipe can report the problem to the user.
- `llm` is the active provider's reachability (Ollama `GET /api/version`, OpenAI-compatible `GET /models`; no generation). `llm_provider` names the active provider, `ollama` or `openai_compat` (NFR-1), so a cloud provider is always visible.

---

## Open WebUI Pipe

### `POST /v1/pipe/files`

`multipart/form-data`: `file` (binary), `openwebui_file_id` (string, 1..128 chars). Headers: auth + `X-OWUI-User-Id` + `X-OWUI-Chat-Id`.

- Resolves or creates the project for the chat. The project is created once per `(user_id, X-OWUI-Chat-Id)`, on the first pipe call.
- Deduplicates on `sha256`. On a duplicate, appends `openwebui_file_id` to the existing row's `openwebui_file_ids` and returns that document.
- Stores the file, inserts `documents`, and enqueues `ingest_document`.

`201`:

```json
{"project_id": "uuid", "document_id": "uuid", "job_id": "uuid|null", "deduplicated": false}
```

`job_id` is null when the upload was deduplicated, unless the existing document is a `role='source'` document that had `failed`: it is then reset to `uploaded` and a fresh `ingest_document` job is queued (`deduplicated: true` with that `job_id`). An `openwebui_file_id` already known in the project returns that document with `deduplicated: true` and `job_id: null` without re-validating or re-queueing; a failed document is retried by attaching the file again (new Open WebUI file id). Errors: `413`, `415`.

### `POST /v1/pipe/chat`

Headers: auth + `X-OWUI-User-Id` + `X-OWUI-Chat-Id`. Request:

```json
{
  "messages": [{"role": "user", "content": "Fill the crisis_update.pptx template using the reports"}],
  "files": [{"openwebui_file_id": "owui-123", "filename": "crisis_update.pptx"}]
}
```

Optional body fields `library_template_id` and `template_document_id` (uuid; at most one, both set → `422`). When one is set, the router LLM is skipped: after the wait for pending ingests the flow maps that library template (copied into the chat's project) or that uploaded document (marked as the template, IR extracted) directly. An unknown id, or an id that belongs to another user's project, ends the stream with an `error` event (`not_found`), then `done`.

Limits: `messages` 1..50 items (`role` `user` or `assistant`; 51 → `422`); `files` up to 200 items; `files[].openwebui_file_id` 1..128 chars; `files[].filename` up to 255 chars.

Response: `text/event-stream`.

| `event` | `data` | Pipe action |
|---|---|---|
| `status` | `{"description": "Embedding ops_report.pdf (12/41)", "done": false}` | `__event_emitter__({"type": "status", "data": …})` |
| `delta` | `{"content": "…markdown…"}` | `yield content` |
| `error` | `{"code": "…", "message": "…"}` | emit status `done: true`, yield message |
| `done` | `{"project_id": "uuid", "mapping_run_id": "uuid|null", "artifact_id": "uuid|null"}` | emit final status `done: true` |

- Event order: `status*` → `delta*` → `error`? → `done`. Every `status` precedes every `delta`, because deltas are buffered until the flow ends.
- While it waits on a job, the stream sends a `: keep-alive` comment line when the status text has not changed. Clients ignore lines starting with `:`.
- Unknown `openwebui_file_id`s and failed ingests are not errors: each becomes a `delta` warning that names the file, and the turn continues.
- A failed `extract_template` or mapping job ends the turn with `error`, then `done`.
- An edit turn (Phase 11) waits on the new run's `render_artifact` job; `done` carries the new `mapping_run_id` and `artifact_id`. A rejected edit is a `delta`, not an `error`.

Routing behavior, including the template library choice (Phase 9), is described in [system-design.md § 9](system-design.md#9-chat-orchestration-chat). Library templates are managed through the CLI (`uv run python -m doc_intel.cli seed-template PATH --name NAME [--description TEXT] [--category TEXT]`, `list-templates`, `show-template ID`, `remove-template ID`) or over HTTP (see [Template library](#template-library), ADR-014). The Pipe drops internal `### Task:` requests before calling this endpoint.

---

## Projects

### `POST /v1/projects`

Body: `{"name": "Q3 incident"}`. Returns `201` with the `Project` (`openwebui_chat_id: null`).

### `GET /v1/projects`

The caller's projects: `{"items": [Project]}`.

### `GET /v1/projects/{project_id}`

Returns `Project`:

```json
{"id": "uuid", "name": "…", "openwebui_chat_id": "…|null", "created_at": "…", "document_count": 4}
```

---

## Documents

### `POST /v1/projects/{project_id}/documents`

`multipart/form-data`: `file`. Behaves like `/v1/pipe/files` without the chat, including the retry of a `failed` duplicate. Returns `201` with `{"document_id", "job_id", "deduplicated"}`.

### `GET /v1/projects/{project_id}/documents`

Returns `{"items": [Document]}`.

### `GET /v1/projects/{project_id}/documents/{document_id}`

Returns `Document`.

### `DELETE /v1/projects/{project_id}/documents/{document_id}`

Deletes the Qdrant points (tenant-filtered), the stored upload and parsed JSON, and the row. Returns `204`.
- Order: the row delete is flushed (so `404`/`409` never touch Qdrant), then the points are deleted, then the transaction commits; files go in a background task after the commit.
- `409` if the document is the template of a `templates` row that has mapping runs.
- `503 upstream_unavailable` if Qdrant can't delete the points; nothing is deleted.

---

## Jobs

### `GET /v1/projects/{project_id}/jobs/{job_id}`

Returns `Job`.

---

## Q&A

### `POST /v1/projects/{project_id}/query`

Non-streaming grounded Q&A, used by the eval suite and direct clients.

```json
{"question": "How many customers were affected?", "document_ids": null}
```

`200`:

```json
{
  "answer_markdown": "About 12,000 customers were affected [1].",
  "citations": [{"marker": 1, "document_id": "uuid", "chunk_id": "uuid", "filename": "ops_report.pdf",
                 "page_number": 4, "section_heading": "Impact", "quote": "approximately 12,000 customers were affected"}],
  "found": true
}
```

Every returned citation has passed the verifier. `found: false` means no verified citation, and `answer_markdown` then says so.

- `question`: 1–2,000 characters (keeps the prompt within `LLM_NUM_CTX`), else `422`. Unknown body fields are `422`.
- No search hits → `found: false` without an LLM call.
- `503 upstream_unavailable` if the embedder, Qdrant or the LLM is down, or the LLM returns invalid JSON twice.

---

## Templates

### `POST /v1/projects/{project_id}/templates`

Body: `{"document_id": "uuid"}`.
- Errors: `404` unknown document or another tenant's; `409 conflict` if the document is still `uploaded` or `parsing`; `415` not `pptx|docx|xlsx`; `422` invalid body; `503 upstream_unavailable` if the Qdrant purge fails (nothing changes).
- Sets `role='template'`, deletes its points, and enqueues `extract_template`. If the document already has a `templates` row, the job reuses it and its latest IR.
- Returns `202` with `{"job_id": "uuid"}`; `job.result` will hold `{template_id, template_ir_id, ir_version}`.

### `GET /v1/projects/{project_id}/templates/{template_id}`

```json
{"id": "uuid", "document_id": "uuid", "format": "pptx", "anchor_count": 58,
 "latest_ir_version": 1, "anchor_map": { "…": "AnchorMap" }}
```

`404` unknown template.

### `GET /v1/projects/{project_id}/templates/{template_id}/irs/{version}`

`200`: `{"id": "uuid", "version": 1, "ir": { "…": "TemplateIR" }, "created_at": "…"}`. Errors: `404` unknown template or version; `422` `version` < 1.

---

## Mapping runs

### `POST /v1/projects/{project_id}/mapping-runs`

Body: `{"template_ir_id": "uuid", "document_ids": null}`.
- `document_ids`: `null` = every `role='source'`, `status='indexed'` document; otherwise 1 to 200 ids, duplicates collapsed.
- Inserts `mapping_runs` (`trigger='initial'`, `version = max(version for this template_ir_id) + 1`, i.e. 1 for the first run) and enqueues `run_mapping` (maps, verifies and renders the artifact).
- Returns `202` with `{"mapping_run_id": "uuid", "job_id": "uuid"}`.
- Errors: `404` `template_ir_id` or any `document_id` not in the project; `422` `document_ids: []`, more than 200 ids, a document that is not an indexed source, or no indexed sources; `409` the version could not be allocated after one retry.

### `GET /v1/projects/{project_id}/mapping-runs/{run_id}`

```json
{
  "id": "uuid", "template_ir_id": "uuid", "parent_run_id": null, "version": 1, "trigger": "initial",
  "status": "completed", "document_ids": ["uuid"],
  "summary": {"populated": 18, "partial": 2, "missing": 3, "conflict": 1, "warnings": []},
  "results": {"incident_summary": { "…": "FieldMappingResult" }},
  "artifact": { "…": "Artifact" },
  "created_at": "…", "finished_at": "…"
}
```

`artifact` is `null` until rendered.

### `POST /v1/projects/{project_id}/mapping-runs/{run_id}/edits`

Applies edits **on top of `{run_id}`**, creating a new run (see [system-design.md § 10](system-design.md#10-conversational-edits-chateditspy)). `{run_id}` must be `completed`, otherwise `409`.

```json
{
  "edits": [
    {"op": "set_value", "field_id": "spokesperson", "value": "Jane Doe"},
    {"op": "choose_candidate", "field_id": "affected_customers", "candidate_index": 0},
    {"op": "clear", "field_id": "next_update_time"}
  ]
}
```

`edits`: 1 to 50 ops; `field_id` up to 64 chars; a `set_value` value up to 10,000 chars. `EditOp` validation:
- `field_id` must exist in the run's IR, at most once per request (fields sharing one fact count as one, see [system-design.md § 10](system-design.md#10-conversational-edits-chateditspy));
- `choose_candidate` requires the field to be `conflict` and `0 <= candidate_index < len(candidates)`;
- `set_value` requires `value` of the field's shape: a non-empty string for `text`; a string or list of strings for `paragraphs`/`bullet_list`; a number or a string that states exactly one number or date for `number`/`currency`/`percent`/`date`; a list of rows for `table`; for `chart`, a list of rows, each a non-empty category followed by one or more numbers (stored canonical).

Any violation → `422` and nothing is applied.

`202`: `{"mapping_run_id": "uuid (new)", "version": 2, "job_id": "uuid"}`. The new run starts at `status = 'rendering'` and its `render_artifact` job writes the next artifact.

Errors: `404` unknown run or another tenant's run; `409` the run is not `completed`, or the version could not be allocated after one retry; `422` as above.

### `GET /v1/projects/{project_id}/mapping-runs/{run_id}/conflicts`

Every `conflict` result of the run, in IR field order: `{"items": [Conflict]}`.

```json
{"items": [{
  "field_key": "affected_customers", "field_label": "Affected customers",
  "slide_number": 3, "section_title": "Impact",
  "candidates": [
    {"index": 0, "value": 1200, "source_filename": "ops_report.pdf", "page_number": 4,
     "verbatim_quote": "about 1,200 customers"}
  ]
}]}
```

- `field_key` is the IR `field_id`; `field_label` is its `label`.
- `slide_number` comes from a pptx anchor id (`pptx:s<N>:`), else `null`.
- `section_title` is the field's `context` (card heading or row label) if it has one; otherwise the slide title (pptx: the `section_path` element after `Slide N`, if the slide has a title) or the last `section_path` element (docx, xlsx); else `null`.
- A result's `provenance` is `rag` (from the sources), `user` (a chat edit or a chosen candidate) or `template` (the deck's own words, always `partial`, no evidence: Phase 39).
- Evidence entries in results may carry an optional `row_id` (provenance id of the table row, e.g. `P1-T2-R04`, set for `derived` values; absent or `null` otherwise).
- `candidates[].index` is the `candidate_index` to send back; `source_filename`, `page_number` and `verbatim_quote` are the first evidence entry of that candidate.
- Fields that share one fact (one edit, see [system-design.md § 10](system-design.md#10-conversational-edits-chateditspy)) appear once, as the first of them in IR order.
- Errors: `404` unknown run or another tenant's run.

### `POST /v1/projects/{project_id}/mapping-runs/{run_id}/resolve-conflicts`

Resolves conflicts as a new version and waits for its render. Makes no LLM call.

```json
{"resolutions": [
  {"field_key": "affected_customers", "candidate_index": 0},
  {"field_key": "spokesperson", "custom_value": "Jane Doe"}
]}
```

- `resolutions`: 1 to 50 items; each has `field_key` (up to 64 chars) and exactly one of `candidate_index` (integer, 0 or more) or `custom_value` (1 to 10,000 chars). Extra fields → `422`.
- A `candidate_index` is a `choose_candidate` edit op and a `custom_value` is a `set_value` edit op (`provenance = user`). They go through the same validation as [`/edits`](#post-v1projectsproject_idmapping-runsrun_idedits), so a custom value must fit the field's type. A field sharing one fact with another resolved field counts as the same field. Any violation → `422` and nothing is applied.
- The new run and its `render_artifact` job are committed first. The request then waits for that job, polling every 0.25 s for at most 60 s.

`200`:

```json
{
  "mapping_run_id": "uuid (new)", "version": 2, "job_id": "uuid",
  "status": "succeeded",
  "artifact": { "…": "Artifact" },
  "remaining_conflicts": [ { "…": "Conflict" } ]
}
```

- `status` is the render job's status. `artifact` is `null` if the render has not finished within the wait (`status` is then `queued` or `running`; poll `GET .../mapping-runs/{mapping_run_id}`) or failed (`status` is `failed`).
- `remaining_conflicts` are the conflicts of the new run, in the shape above.
- Errors: `404` unknown run or another tenant's run; `409` the run is not `completed`, or the version could not be allocated after one retry; `422` as above.

---

## Template library

The library is global (no project in the path). Every route needs `Authorization: Bearer <PIPE_SHARED_SECRET>` and `X-OWUI-User-Id`; the bearer-secret holder is the operator of this single-operator deployment ([ADR-014](DECISIONS.md)). Chat users still get a per-project copy when they pick a template (copy-on-use, ADR-012).

`Scan` (in-memory, lost on restart):

```json
{"scan_id": "uuid", "name": "Weekly status", "status": "scanning",
 "progress": {"done": 2, "total": 10, "part": "slide 3"},
 "template_id": null, "error_code": null}
```

- `status`: `scanning`, `ready` (`template_id` set) or `failed` (`error_code` set, for example `ir_invalid` or `upstream_unavailable`; never exception text).
- `progress` is `null` before the first IR batch reports and once the scan has finished; `done` is the number of batches finished before the current one, `part` is `slide N` / `sheet N` or `null`.

### `GET /v1/library/templates`

```json
{
  "items": [{
    "id": "uuid", "name": "Weekly status", "description": "…", "category": "ops",
    "format": "pptx", "filename": "status.pptx", "size_bytes": 48211,
    "created_at": "…", "slide_count": 10, "field_count": 24, "table_count": 2,
    "chart_count": 1, "anchor_count": 61, "scan_status": "ready"
  }],
  "scans": [ { "…": "Scan" } ]
}
```

- `items` are the registered templates by name. `slide_count` is the highest `pptx:s<N>:` among the AnchorMap's anchor ids (a trailing slide without anchors is not counted); `null` for docx and xlsx. `field_count` = IR fields; `table_count` = distinct native tables written by fields (`fill_table_rows` or table-cell anchors); `chart_count` = fields of type `chart`.
- `scans` are the scans that are in flight or failed. A finished scan is an `items` entry instead.

### `POST /v1/library/templates`

`multipart/form-data`: `file` (PPTX, DOCX or XLSX), `name` (1 to 100 chars), `description` (0 to 500, optional), `category` (0 to 50, optional).

In the request: the upload is validated (size and type), the name and file hash must be new, and the AnchorMap is built. The IR build then runs in the background.

`202`: `{"scan_id": "uuid"}`. Poll `GET /v1/library/scans/{scan_id}`.

The file is also saved as `TEMPLATES_DIR/<basename of the upload>` (created if missing) so the folder stays the source of truth ([ADR-017](DECISIONS.md)); it stays if the scan fails, and the next sync retries it. `row.filename` is that basename.

Errors: `409` a template with this name or file exists, or `TEMPLATES_DIR` already holds a file with that name; `413`; `415` (not a PPTX/DOCX/XLSX, or content does not match); `422` a bad field, an unusable file name (empty or starting with a dot), an unreadable template or one with no fillable location.

### `GET /v1/library/scans/{scan_id}`

Returns a `Scan`. `404` unknown id (including after a restart).

### `DELETE /v1/library/templates/{id}`

Removes the row, then the stored file (as the CLI's `remove-template`), then `TEMPLATES_DIR/<filename>` if it is a regular file in that folder (a missing file is fine; a path that resolves outside the folder is never touched). Copies already adopted into projects are untouched. `204`; `404` unknown id.

### `POST /v1/templates/sync`

Syncs `TEMPLATES_DIR` into the library in the background (system-design § 5.1). The same bearer auth. `202`: `{"status": "started"}`; `409` when a sync or an upload scan is already running. Progress shows as entries in `GET /v1/library/templates` `scans`. The sync also runs once at startup. A missing `TEMPLATES_DIR` disables it: nothing is added or pruned.

---

## Artifacts

### `GET /v1/projects/{project_id}/artifacts`

Returns `{"items": [Artifact]}`; each `download_url` is freshly signed. Ties on `created_at` are ordered by `id` desc. `download_url` = `{PUBLIC_BASE_URL without trailing slash}/v1/artifacts/{id}/download?exp=&sig=`.

### `GET /v1/artifacts/{artifact_id}/download?exp={unix}&sig={hex}`

No bearer auth: the signature is the credential.
- `sig = HMAC_SHA256(SIGNING_SECRET, f"{artifact_id}|{user_id}|{exp}")`, where `user_id` is the artifact's owner from the DB.
- Check order:
  1. unknown `artifact_id`, or its file missing/unreadable → `404`;
  2. bad or missing `sig` → `403 signature_invalid`;
  3. `exp` in the past → `410 link_expired`.
- A non-integer `exp` → `422`.

`200` streams the file with `Content-Disposition: attachment; filename="<artifacts.filename>"` and the correct OOXML `Content-Type`. Response headers also include `X-Content-Type-Options: nosniff` and `Cache-Control: private, no-store`; `filename` is ASCII `[A-Za-z0-9._-]` (see [system-design.md § 8](system-design.md#8-surgical-writers-stage-4)).
