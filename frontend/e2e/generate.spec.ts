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
