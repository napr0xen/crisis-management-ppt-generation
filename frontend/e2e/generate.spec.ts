import { execFileSync } from "node:child_process";
import { statSync } from "node:fs";
import path from "node:path";
import { expect, test as base, type Page } from "@playwright/test";

const TMP = path.join(import.meta.dirname, ".tmp");
const file = (name: string) => path.join(TMP, name);

// every test fails on an uncaught page error or a console error
const test = base.extend<{ noPageErrors: void }>({
  noPageErrors: [
    async ({ page }, use) => {
      const errors: string[] = [];
      page.on("pageerror", (e) => errors.push(`pageerror: ${e.message}`));
      page.on("console", (m) => {
        // Chrome's own log of a 4xx, which the bad-input tests provoke on purpose; a 5xx still fails
        const http = m.text().startsWith("Failed to load resource: the server responded with a status of 4");
        if (m.type() === "error" && !http) errors.push(`console: ${m.text()}`);
      });
      await use();
      expect(errors).toEqual([]);
    },
    { auto: true },
  ],
});

async function open(page: Page, token: string) {
  await page.goto("/");
  await page.getByLabel(/API token/).fill(token);
  await page.getByRole("button", { name: "Save" }).click();
  await page.getByRole("button", { name: "Start a new chat" }).click();
}

async function attach(page: Page, ...names: string[]) {
  const chooser = page.waitForEvent("filechooser");
  await page.getByRole("button", { name: "Attach" }).click();
  await (await chooser).setFiles(names.map(file));
}

test("upload, generate with progress, download a valid deck", async ({ page }, info) => {
  await open(page, process.env.E2E_TOKEN!);
  await attach(page, "falcon_notes.docx", "status_template.pptx");
  await page.getByLabel("Template", { exact: true }).selectOption("att:status_template.pptx");
  await page.getByRole("button", { name: "Send" }).click();

  // progress is shown while the job runs, then the download card replaces it
  await expect(page.getByText("Ingesting", { exact: true })).toBeVisible();
  const card = page.getByRole("link", { name: /status_template_v1\.pptx/ }); // the download card
  await expect(card).toBeVisible({ timeout: 14 * 60_000 });
  await expect(page.getByRole("button", { name: "Send" })).toBeEnabled();
  await expect(page.getByText(/Could not upload/)).toHaveCount(0);

  const download = page.waitForEvent("download");
  await card.click();
  const saved = info.outputPath("filled.pptx");
  await (await download).saveAs(saved);
  expect(statSync(saved).size).toBeGreaterThan(10_000);
  const text = execFileSync(
    path.join(import.meta.dirname, "../../.venv/bin/python"),
    [
      "-c",
      "import sys; from pptx import Presentation as P; " +
        "print(' '.join(s.text_frame.text for sl in P(sys.argv[1]).slides " +
        "for s in sl.shapes if s.has_text_frame))",
      saved,
    ],
    { encoding: "utf8" },
  );
  expect(text).toContain("Priya Nair");
  expect(text).toContain("4.2");
  expect(text).not.toContain("{{");
});

test("a file that is not what it claims is reported", async ({ page }) => {
  await open(page, process.env.E2E_TOKEN!);
  await attach(page, "broken.pdf");
  await page.getByRole("button", { name: "Send" }).click();
  await expect(page.getByText(/Could not upload broken\.pdf/)).toBeVisible();
});

test("a wrong API token is rejected and shown", async ({ page }) => {
  await open(page, "x".repeat(40));
  await attach(page, "falcon_notes.docx");
  await page.getByRole("button", { name: "Send" }).click();
  await expect(page.getByText(/Could not upload falcon_notes\.docx/)).toBeVisible();
  await expect(page.getByRole("link", { name: /Download/ })).toHaveCount(0);
});

test("escape marks in a reply are not shown", async ({ page }) => {
  // the reply is faked: this is about rendering, not the model
  const content = String.raw`Source: falcon\_notes.docx \[draft] **bold \_x**`;
  const done = { project_id: "p", mapping_run_id: null, artifact_id: null };
  await page.route("**/v1/pipe/chat", (route) =>
    route.fulfill({
      contentType: "text/event-stream",
      body:
        `event: delta\ndata: ${JSON.stringify({ content })}\n\n` +
        `event: done\ndata: ${JSON.stringify(done)}\n\n`,
    }),
  );
  await open(page, process.env.E2E_TOKEN!);
  await page.getByRole("textbox").fill("Where is it from?");
  await page.getByRole("button", { name: "Send" }).click();
  await expect(page.getByText("Source: falcon_notes.docx [draft]")).toBeVisible();
  await expect(page.locator("strong", { hasText: "bold _x" })).toBeVisible();
  await expect(page.getByText(/\\/)).toHaveCount(0);
});

test("a queued job is shown as waiting and blocks a second send", async ({ page }) => {
  // route.fulfill sends a body in one piece, so fetch is faked to hold the stream open
  await page.addInitScript(() => {
    const real = window.fetch;
    const w = window as any;
    w.chats = 0;
    window.fetch = async (input, init) => {
      if (!String(input).endsWith("/v1/pipe/chat")) return real(input, init);
      w.chats += 1;
      return new Response(new ReadableStream({ start: (c) => void (w.sse = c) }));
    };
  });
  const push = (event: string, data: object) =>
    page.evaluate(
      (frame) => (window as any).sse.enqueue(new TextEncoder().encode(frame)),
      `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`,
    );
  await open(page, process.env.E2E_TOKEN!);
  const box = page.getByRole("textbox");
  const send = page.getByRole("button", { name: "Send" });
  await box.fill("Where is it from?");
  await send.click();
  await expect.poll(() => page.evaluate(() => (window as any).chats)).toBe(1);

  const waiting = page.getByText("Waiting for another job to finish");
  const stepper = page.getByRole("listitem").filter({ hasText: "Ingesting" });
  await push("status", { description: "Waiting for another job to finish", done: false });
  await expect(waiting).toBeVisible();
  await expect(stepper).toBeVisible();
  await expect(send).toBeDisabled();
  await box.fill("And a second one?");
  await box.press("Enter"); // Enter submits the form without the button
  await expect(box).toHaveValue("And a second one?");
  expect(await page.evaluate(() => (window as any).chats)).toBe(1);

  await push("delta", { content: "All finished." });
  await push("done", { project_id: "p", mapping_run_id: null, artifact_id: null });
  await page.evaluate(() => (window as any).sse.close());
  await expect(page.getByText("All finished.")).toBeVisible();
  await expect(waiting).toHaveCount(0);
  await expect(stepper).toHaveCount(0);
  await expect(send).toBeEnabled();
});

// uploads reach the real backend; only the chat reply is faked, and its request body returned
async function sendAndCapture(page: Page) {
  const done = { project_id: "p", mapping_run_id: null, artifact_id: null };
  await page.route("**/v1/pipe/chat", (route) =>
    route.fulfill({
      contentType: "text/event-stream",
      body: `event: done\ndata: ${JSON.stringify(done)}\n\n`,
    }),
  );
  const request = page.waitForRequest("**/v1/pipe/chat");
  await page.getByRole("button", { name: "Send" }).click();
  const body = (await request).postDataJSON();
  await expect(page.getByRole("button", { name: "Send" })).toBeEnabled();
  return body;
}

test("a Word source alone is not sent as the template", async ({ page }) => {
  await open(page, process.env.E2E_TOKEN!);
  await attach(page, "falcon_notes.docx");
  const body = await sendAndCapture(page);
  expect(body.files).toMatchObject([{ filename: "falcon_notes.docx" }]);
  expect(body).not.toHaveProperty("template_document_id");
  expect(body).not.toHaveProperty("library_template_id");
});

test("the picked deck, not the source, is sent as the template", async ({ page }) => {
  const uploads: Promise<{ document_id: string }>[] = [];
  page.on("response", (r) => {
    if (r.url().endsWith("/v1/pipe/files")) uploads.push(r.json());
  });
  await open(page, process.env.E2E_TOKEN!);
  await attach(page, "falcon_notes.docx", "status_template.pptx");
  await page.getByLabel("Template", { exact: true }).selectOption("att:status_template.pptx");
  const body = await sendAndCapture(page);
  // files upload one at a time, in the order attached
  const [docx, pptx] = await Promise.all(uploads);
  expect(pptx.document_id).toBeTruthy(); // a failed upload has no id and sends no template
  expect(pptx.document_id).not.toBe(docx.document_id);
  expect(body.template_document_id).toBe(pptx.document_id);
  expect(body).not.toHaveProperty("library_template_id");
});

// a saved chat is put in the browser before the app starts; no model or job is involved
async function seed(page: Page, ...sessions: { messages: object[] }[]) {
  const saved = sessions.map((s, i) => ({ id: `s${i}`, title: `Chat ${i}`, createdAt: i, ...s }));
  await page.addInitScript(
    ([chats, settings]) => {
      if (localStorage.getItem("docintel.sessions")) return;
      localStorage.setItem("docintel.sessions", chats);
      localStorage.setItem("docintel.settings", settings);
    },
    [JSON.stringify(saved), JSON.stringify({ token: process.env.E2E_TOKEN, userId: "local-user" })],
  );
  await page.goto("/");
}

for (const [width, height] of [
  [320, 568],
  [375, 667],
  [574, 400],
]) {
  test(`the chat is usable at ${width}x${height}`, async ({ page }) => {
    await page.setViewportSize({ width, height });
    await seed(page, ...Array.from({ length: 30 }, () => ({ messages: [] })));
    await expect(page.getByRole("button", { name: "Send" })).toBeInViewport({ ratio: 1 });
    await expect(page.getByRole("button", { name: "Attach" })).toBeInViewport({ ratio: 1 });
    expect((await page.getByRole("textbox").boundingBox())!.width).toBeGreaterThan(200);
    await page.getByRole("button", { name: "New chat or templates" }).click();
    // a trial click fails if the menu is clipped or covered
    await page.getByRole("button", { name: "New chat", exact: true }).click({ trial: true });
  });
}

test("a reload during a job does not leave the chat stuck", async ({ page }) => {
  await seed(page, {
    messages: [{ id: "a", role: "assistant", content: "", pending: true, stage: "mapping" }],
  });
  await expect(page.getByText(/Connection lost/)).toBeVisible();
  await expect(page.getByRole("button", { name: "Send" })).toBeEnabled();
});

const link = (v: string) => `http://127.0.0.1:8010/v1/artifacts/a1/download?exp=1&sig=${v}`;
const deck = (v: string) => ({
  id: "a1",
  mapping_run_id: "r",
  format: "pptx",
  filename: "deck_v1.pptx",
  size_bytes: 2048,
  download_url: link(v),
  created_at: "2026-01-01T00:00:00Z",
});
const finished = {
  id: "a",
  role: "assistant",
  content: `Filled 3 fields.\n\n[Download the filled template](${link("old")})\nThe download link expires, so download the file soon.`,
  projectId: "p",
  runId: "r",
  artifact: deck("old"),
};

for (const [name, status, used] of [
  ["a fresh link is used for the download", 200, "new"],
  ["the saved link is used when no fresh one can be fetched", 404, "old"],
] as const) {
  test(name, async ({ page }) => {
    await page.route("**/mapping-runs/r", (route) =>
      route.fulfill({ status, json: { id: "r", artifact: deck("new") } }),
    );
    await page.route("**/v1/artifacts/**", (route) =>
      route.fulfill({ headers: { "content-disposition": "attachment; filename=deck.pptx" }, body: "x" }),
    );
    await seed(page, { messages: [finished] });
    await expect(page.getByText("Filled 3 fields.")).toBeVisible();
    // the link written into the reply expires too: the card is the one download
    await expect(page.getByText(/Download the filled template|link expires/)).toHaveCount(0);
    const download = page.waitForEvent("download");
    await page.getByRole("link", { name: /deck_v1\.pptx/ }).click();
    expect((await download).url()).toBe(link(used));
  });
}

test("a reply that stops before it is done is reported", async ({ page }) => {
  await page.route("**/v1/pipe/chat", (route) =>
    route.fulfill({
      contentType: "text/event-stream",
      body: `event: delta\ndata: ${JSON.stringify({ content: "Half an answer" })}\n\n`,
    }),
  );
  await seed(page, { messages: [] });
  await page.getByRole("textbox").fill("Where is it from?");
  await page.getByRole("button", { name: "Send" }).click();
  await expect(page.getByText(/Connection lost/)).toBeVisible();
  await expect(page.getByRole("button", { name: "Send" })).toBeEnabled();
});

test("a re-render that never finishes is reported", async ({ page }) => {
  const conflict = {
    field_key: "owner",
    field_label: "Owner",
    slide_number: 1,
    section_title: null,
    candidates: [
      { index: 0, value: "Ann", source_filename: "a.docx", page_number: null, verbatim_quote: "Ann" },
    ],
  };
  await page.route("**/resolve-conflicts", (route) =>
    route.fulfill({
      json: { mapping_run_id: "r2", version: 2, job_id: "j", status: "rendering", artifact: null, remaining_conflicts: [] },
    }),
  );
  await page.route("**/mapping-runs/r2", (route) =>
    route.fulfill({ json: { id: "r2", status: "rendering", artifact: null } }),
  );
  await page.clock.install();
  await seed(page, { messages: [{ ...finished, conflicts: [conflict] }] });
  await page.getByRole("button", { name: /Ann/ }).click();
  await page.getByRole("button", { name: /Apply/ }).click();
  const gaveUp = page.getByText(/taking longer than expected/);
  await expect
    .poll(
      async () => {
        await page.clock.runFor(10_000);
        return gaveUp.count();
      },
      { timeout: 60_000, intervals: [100] },
    )
    .toBe(1);
  // with no card for the new version, the old version's link must not come back
  await expect(page.getByText(/Download the filled template|link expires/)).toHaveCount(0);
});

test("every template column can be reached on a narrow screen", async ({ page }) => {
  const template = {
    id: "t", name: "quarterly_department_review", description: "", category: null, format: "pptx",
    filename: "quarterly_department_review.pptx", size_bytes: 1, created_at: "2026-01-01T00:00:00Z",
    slide_count: 8, field_count: 119, table_count: 0, chart_count: 0, anchor_count: 1, scan_status: "ready",
  };
  await page.route("**/v1/library/templates", (route) =>
    route.fulfill({ json: { items: [template], scans: [] } }),
  );
  await page.setViewportSize({ width: 375, height: 667 });
  await seed(page, { messages: [] });
  await page.getByRole("button", { name: "Templates", exact: true }).click();
  const remove = page.getByRole("button", { name: "Delete" });
  // scrolls as a user can (a hidden overflow does not), then the button must be on screen
  const section = page.locator("section", { has: page.getByRole("table") });
  expect(await section.evaluate((el) => getComputedStyle(el).overflowX)).toBe("auto");
  await remove.scrollIntoViewIfNeeded();
  await expect(remove).toBeInViewport({ ratio: 1 });
});

const sse = (event: string, data: object) => `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`;
const ran = { project_id: "p", mapping_run_id: "r", artifact_id: "a1" };
const run = { id: "r", status: "completed", summary: {}, artifact: deck("new") };
const card = (page: Page) => page.getByRole("link", { name: /deck_v1\.pptx/ });

async function ask(page: Page) {
  await page.getByRole("textbox").fill("Fill it");
  await page.getByRole("button", { name: "Send" }).click();
}

test("a finished deck is shown although reading it failed at first", async ({ page }) => {
  let reads = 0;
  await page.route("**/v1/pipe/chat", (route) =>
    route.fulfill({ contentType: "text/event-stream", body: sse("done", ran) }),
  );
  // a 4xx, as the page-error fixture rejects a 5xx
  await page.route("**/mapping-runs/r", (route) =>
    reads++ < 2 ? route.fulfill({ status: 429, json: {} }) : route.fulfill({ json: run }),
  );
  await page.route("**/mapping-runs/r/conflicts", (route) => route.fulfill({ json: { items: [] } }));
  await seed(page, { messages: [] });
  await ask(page);
  await expect(card(page)).toBeVisible();
});

test("a scan the server no longer knows stops showing as scanning", async ({ page }) => {
  const scan = { scan_id: "s", name: "lost_scan", status: "scanning", progress: null, template_id: null, error_code: null };
  let polls = 0;
  await page.route("**/v1/library/templates", (route) =>
    route.fulfill({ json: { items: [], scans: polls > 1 ? [] : [scan] } }),
  );
  // the first error is not a 404 and must keep the scan polling
  await page.route("**/v1/library/scans/s", (route) =>
    route.fulfill({ status: polls++ ? 404 : 429, json: {} }),
  );
  await seed(page, { messages: [] });
  await page.getByRole("button", { name: "Templates", exact: true }).click();
  await expect(page.getByText("lost_scan")).toBeVisible();
  await expect(page.getByText("lost_scan")).toHaveCount(0);
  expect(polls).toBe(2);
});

test("a double click uploads a template once", async ({ page }) => {
  let posts = 0;
  await page.route("**/v1/library/templates", async (route) => {
    if (route.request().method() !== "POST") return route.fulfill({ json: { items: [], scans: [] } });
    posts++;
    await new Promise((ok) => setTimeout(ok, 500));
    await route.fulfill({ status: 429, json: { error: { message: "busy now" } } });
  });
  await seed(page, { messages: [] });
  await page.getByRole("button", { name: "Templates", exact: true }).click();
  await page.locator('input[type="file"]').setInputFiles(file("status_template.pptx"));
  const upload = page.getByRole("button", { name: "Upload & scan" });
  await upload.dblclick();
  await expect(page.getByText("busy now")).toBeVisible();
  expect(posts).toBe(1);
  await expect(upload).toBeEnabled(); // a failed upload can be tried again
});

test("Enter during IME composition does not send", async ({ page }) => {
  await seed(page, { messages: [] });
  const box = page.getByRole("textbox");
  await box.fill("にほん");
  await box.dispatchEvent("keydown", { key: "Enter", isComposing: true });
  await expect(box).toHaveValue("にほん");
});

test("a chosen template that fails to upload sends no chat", async ({ page }) => {
  let chats = 0;
  await page.route("**/v1/pipe/chat", (route) => {
    chats++;
    return route.fulfill({ contentType: "text/event-stream", body: sse("done", ran) });
  });
  await page.route("**/v1/pipe/files", (route) =>
    route.fulfill({ status: 422, json: { error: { message: "bad deck" } } }),
  );
  await seed(page, { messages: [] });
  await attach(page, "status_template.pptx");
  await page.getByLabel("Template", { exact: true }).selectOption("att:status_template.pptx");
  await page.getByRole("button", { name: "Send" }).click();
  await expect(page.getByText("Could not upload status_template.pptx: bad deck")).toBeVisible();
  await expect(page.getByRole("button", { name: "Send" })).toBeEnabled();
  expect(chats).toBe(0);
  // the draft comes back, so nothing has to be attached again
  await expect(page.getByRole("button", { name: "Remove status_template.pptx" })).toBeVisible();
  await expect(page.getByLabel("Template", { exact: true })).toHaveValue("att:status_template.pptx");
});

test("a failed template upload does not overwrite what was typed meanwhile", async ({ page }) => {
  let fail!: () => void;
  const held = new Promise<void>((ok) => (fail = ok));
  await page.route("**/v1/pipe/files", async (route) => {
    await held;
    await route.fulfill({ status: 422, json: { error: { message: "bad deck" } } });
  });
  await seed(page, { messages: [] });
  await attach(page, "status_template.pptx");
  await page.getByLabel("Template", { exact: true }).selectOption("att:status_template.pptx");
  await ask(page);
  await page.getByRole("textbox").fill("newer draft");
  fail();
  await expect(page.getByText(/Could not upload/)).toBeVisible();
  await expect(page.getByRole("textbox")).toHaveValue("newer draft");
});

// the API as it looks after a reload: the chat's project and its artifacts, newest first
async function fakeProject(page: Page, artifacts: () => object[]) {
  const calls = { projects: 0 };
  await page.route(/\/v1\/projects(\?.*)?$/, (route) => {
    calls.projects++;
    const items = ["s0", "s1"].map((chat) => ({ id: "p", openwebui_chat_id: chat }));
    return route.fulfill({ json: { items } });
  });
  await page.route("**/v1/projects/p/artifacts", (route) =>
    route.fulfill({ json: { items: artifacts() } }),
  );
  await page.route("**/mapping-runs/r", (route) => route.fulfill({ json: run }));
  await page.route("**/mapping-runs/r/conflicts", (route) => route.fulfill({ json: { items: [] } }));
  return calls;
}
const lostReply = (startedAt: number) => ({ id: "a", role: "assistant", content: "", pending: true, startedAt });
const at = (ms: number) => ({ ...deck("new"), created_at: new Date(ms).toISOString() });

test("a deck finished after a reload is shown, an older one is not", async ({ page }) => {
  const startedAt = Date.now() - 60_000;
  const old = { ...at(startedAt - 1000), mapping_run_id: "old" };
  let reads = 0;
  await fakeProject(page, () => (reads++ ? [at(startedAt + 1000), old] : [old]));
  await seed(page, { messages: [lostReply(startedAt)] });
  await expect(page.getByText(/Connection lost/)).toBeVisible();
  await expect(page.getByRole("button", { name: "Send" })).toBeEnabled();
  await expect.poll(() => reads).toBe(1);
  await expect(card(page)).toHaveCount(0);
  await expect(card(page)).toBeVisible({ timeout: 15_000 });
  await expect(page.getByText(/Connection lost/)).toHaveCount(0);
});

test("a reply that lost its stream picks up the deck", async ({ page }) => {
  await page.route("**/v1/pipe/chat", (route) =>
    route.fulfill({ contentType: "text/event-stream", body: sse("delta", { content: "Half" }) }),
  );
  await fakeProject(page, () => [at(Date.now() + 1000)]);
  await seed(page, { messages: [] });
  await ask(page);
  await expect(card(page)).toBeVisible();
});

test("a stream that breaks mid-way counts as a lost reply", async ({ page }) => {
  await page.addInitScript(() => {
    const real = window.fetch;
    window.fetch = async (input, init) => {
      if (!String(input).endsWith("/v1/pipe/chat")) return real(input, init);
      return new Response(new ReadableStream({ pull: (c) => c.error(new TypeError("network error")) }));
    };
  });
  await fakeProject(page, () => [at(Date.now() + 1000)]);
  await seed(page, { messages: [] });
  await ask(page);
  await expect(card(page)).toBeVisible();
});

test("a chat that can re-render is not searched for a lost deck", async ({ page }) => {
  const calls = await fakeProject(page, () => [at(Date.now())]);
  const earlier = { id: "e", role: "assistant", content: "Earlier", version: 2 };
  await seed(page, { messages: [earlier, lostReply(Date.now() - 60_000)] });
  await expect(page.getByText(/Connection lost/)).toBeVisible();
  await page.waitForTimeout(1000);
  expect(calls.projects).toBe(0);
});

test("a deck whose first reads all fail is picked up later", async ({ page }) => {
  await page.route("**/v1/pipe/chat", (route) =>
    route.fulfill({ contentType: "text/event-stream", body: sse("done", ran) }),
  );
  await fakeProject(page, () => [at(Date.now() + 1000)]);
  // faked in the page: a real 502 would trip the console-error guard
  await page.addInitScript(() => {
    const real = window.fetch;
    let reads = 0;
    window.fetch = async (input, init) =>
      /mapping-runs\/r$/.test(String(input)) && reads++ < 4
        ? new Response("", { status: 502 })
        : real(input, init);
  });
  await seed(page, { messages: [] });
  await ask(page);
  await expect(card(page)).toBeVisible({ timeout: 20_000 });
});

test("looking for a lost deck stops after an hour or a new message", async ({ page }) => {
  const calls = await fakeProject(page, () => []);
  await page.route("**/v1/pipe/chat", (route) =>
    route.fulfill({ contentType: "text/event-stream", body: sse("done", { ...ran, mapping_run_id: null }) }),
  );
  await page.clock.install();
  await seed(page, { messages: [lostReply(Date.now() - 3_590_000)] }, { messages: [lostReply(Date.now())] });
  await expect.poll(() => calls.projects).toBe(1);
  await page.clock.runFor(60_000);
  const expired = calls.projects;
  expect(expired).toBeLessThanOrEqual(3); // ten seconds were left of the hour
  await page.getByRole("button", { name: "Chat 1" }).click();
  await expect.poll(() => calls.projects).toBeGreaterThan(expired);
  await ask(page);
  await expect(page.getByText("Fill it").last()).toBeVisible();
  await expect(page.getByRole("button", { name: "Send" })).toBeEnabled();
  const before = calls.projects;
  await page.clock.runFor(30_000);
  expect(calls.projects).toBe(before);
});

test("the status line is announced and does not scroll the chat", async ({ page }) => {
  // route.fulfill sends a body in one piece, so fetch is faked to hold the stream open
  await page.addInitScript(() => {
    const real = window.fetch;
    const w = window as any;
    w.scrolls = 0;
    Element.prototype.scrollIntoView = () => void w.scrolls++;
    window.fetch = async (input, init) => {
      if (!String(input).endsWith("/v1/pipe/chat")) return real(input, init);
      return new Response(new ReadableStream({ start: (c) => void (w.sse = c) }));
    };
  });
  const push = async (event: string, data: object) => {
    await page.waitForFunction(() => (window as any).sse);
    await page.evaluate(
      (frame) => (window as any).sse.enqueue(new TextEncoder().encode(frame)),
      sse(event, data),
    );
  };
  await seed(page, { messages: [] });
  await ask(page);
  const live = page.locator('[aria-live="polite"]');
  const scrolls = () => page.evaluate(() => (window as any).scrolls as number);
  await push("status", { description: "Mapping 1/9" });
  await expect(page.getByText("Mapping 1/9")).toBeVisible();
  const before = await scrolls();
  await push("status", { description: "Mapping 2/9" });
  await expect(page.getByText("Mapping 2/9")).toBeVisible();
  expect.soft(await scrolls()).toBe(before);
  await expect.soft(live).toHaveText("Mapping 2/9");
  await push("delta", { content: "New text" });
  await expect.poll(scrolls).toBeGreaterThan(before);
});

test("the template file input is reachable by keyboard", async ({ page }) => {
  await seed(page, { messages: [] });
  await page.getByRole("button", { name: "Templates", exact: true }).click();
  const input = page.locator('input[type="file"]');
  const label = page.locator("label", { has: input });
  const shadow = () => label.evaluate((el) => getComputedStyle(el).boxShadow);
  const plain = await shadow();
  await input.focus();
  await expect(input).toBeFocused();
  expect(await shadow()).not.toBe(plain);
});

test("Escape closes settings only once a token is saved", async ({ page }) => {
  await page.goto("/");
  const dialog = page.getByRole("heading", { name: "Connection" });
  await expect(dialog).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(dialog).toBeVisible();
  await page.getByLabel(/API token/).fill("x".repeat(40));
  await page.getByRole("button", { name: "Save" }).click();
  await page.getByRole("button", { name: "Settings" }).click();
  await expect(dialog).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);
});
