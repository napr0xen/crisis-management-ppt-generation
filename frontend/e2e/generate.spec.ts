import { execFileSync } from "node:child_process";
import { statSync } from "node:fs";
import path from "node:path";
import { expect, test, type Page } from "@playwright/test";

const TMP = path.join(import.meta.dirname, ".tmp");
const file = (name: string) => path.join(TMP, name);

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
