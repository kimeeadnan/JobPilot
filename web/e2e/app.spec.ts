import { readFile } from "node:fs/promises";
import { expect, type Page, test } from "@playwright/test";

const JD = "Junior AI Engineer at Acme Sdn Bhd, Kuala Lumpur. Requirements: Python, Docker, 1+ years experience.";
const CV = "Ali bin Abu. Skills: Python, torch, SQL, Git. AI Intern at Foo Corp. Built a RAG chatbot in Python for HR.";

const analyzeButton = (page: Page) => page.getByRole("button", { name: "Analyze", exact: true });

async function uploadResume(page: Page, name = "cv.txt", content = CV) {
  await page.locator("input[type=file]").setInputFiles({ name, mimeType: "text/plain", buffer: Buffer.from(content) });
}

async function analyze(page: Page, jd = JD) {
  await page.goto("/");
  await uploadResume(page);
  await expect(page.getByText("Ali bin Abu")).toBeVisible();
  await page.getByLabel("Job description").fill(jd);
  await analyzeButton(page).click();
}

test("analyze a job, edit the letter, save it, track it", async ({ page }) => {
  await analyze(page);
  await expect(page.getByText(/✓ Parsed JD/)).toBeVisible(); // steps arrive live, before the result
  await expect(page.getByText("50", { exact: true })).not.toBeVisible();
  await expect(page.getByRole("heading", { name: "Junior AI Engineer" })).toBeVisible();
  await expect(page.getByText("50", { exact: true })).toBeVisible();

  await page.getByRole("button", { name: "Skill gaps" }).click();
  await expect(page.getByText("Dockerise a project")).toBeVisible();

  await page.getByRole("button", { name: "Cover letter" }).click();
  await page.getByLabel("Cover letter").fill("My edited letter");
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "Download report" }).click();
  const report = await readFile(await (await download).path(), "utf8");
  expect(report).toContain("My edited letter");

  await page.getByRole("button", { name: "Save to tracker" }).click();
  await expect(page.getByRole("button", { name: "Saved to tracker" })).toBeDisabled();

  await page.reload(); // the result and the edit survive
  await page.getByRole("button", { name: "Cover letter" }).click();
  await expect(page.getByLabel("Cover letter")).toHaveValue("My edited letter");
  await expect(page.getByRole("button", { name: "Saved to tracker" })).toBeDisabled();

  await page.getByRole("link", { name: "Tracker" }).click();
  await expect(page.getByRole("row", { name: /Acme Sdn Bhd/ })).toContainText("50");
  await page.getByRole("link", { name: "Insights" }).click();
  await expect(page.getByText("Docker", { exact: true })).toBeVisible();
});

test("an analysis keeps running while you visit another page", async ({ page }) => {
  await analyze(page);
  await page.getByRole("link", { name: "Tracker" }).click();
  await expect(page.getByText("Analysis running")).toBeVisible();
  await expect(page.getByText("Analysis running")).toBeHidden();
  await page.getByRole("link", { name: "Analyze" }).click();
  await expect(page.getByRole("heading", { name: "Junior AI Engineer" })).toBeVisible();
});

test("stop, then run again", async ({ page }) => {
  await analyze(page);
  await page.getByRole("button", { name: "Stop" }).click();
  await expect(page.getByRole("alert").filter({ hasText: /./ })).toHaveCount(0);
  await analyzeButton(page).click();
  await expect(page.getByRole("heading", { name: "Junior AI Engineer" })).toBeVisible();
});

test("errors are shown in plain words", async ({ page }) => {
  await page.goto("/");
  await expect(analyzeButton(page)).toBeDisabled();
  await uploadResume(page, "cv.pdf", "not a pdf");
  await expect(page.getByText(/damaged or password-protected/)).toBeVisible();

  await analyze(page, `${JD} FAIL`);
  await expect(page.getByText("Gemini quota used up.")).toBeVisible();
  await expect(analyzeButton(page)).toBeEnabled();
});

test("tracker: add, change status, edit notes, delete only that row", async ({ page }) => {
  await page.goto("/tracker");
  await page.getByText("Add one by hand").click();
  for (const company of ["Alpha", "Beta"]) {
    await page.getByLabel("Company").fill(company);
    await page.getByLabel("Role").fill("Engineer");
    await page.getByRole("button", { name: "Add" }).click();
    await expect(page.getByRole("row", { name: new RegExp(company) })).toBeVisible();
  }
  const alpha = page.getByRole("row", { name: /Alpha/ });
  await alpha.getByRole("combobox").selectOption("applied");
  await expect(alpha).toContainText(/\d{4}-\d\d-\d\d/);
  await alpha.getByRole("textbox").fill("HR replied");
  await alpha.getByRole("textbox").press("Enter");
  await expect(page.getByRole("alert").filter({ hasText: /./ })).toHaveCount(0);

  await page.getByRole("button", { name: "Delete Engineer at Beta" }).click();
  await page.getByRole("button", { name: "Delete it" }).click();
  await expect(page.getByRole("row", { name: /Beta/ })).toHaveCount(0);

  await page.reload();
  await expect(alpha.getByRole("textbox")).toHaveValue("HR replied");
  await expect(alpha.getByRole("combobox")).toHaveValue("applied");
});

for (const path of ["/", "/tracker", "/insights"]) {
  test(`${path} fits a phone screen`, async ({ page }) => {
    await page.setViewportSize({ width: 360, height: 740 });
    if (path === "/") {
      await analyze(page);
      await expect(page.getByRole("heading", { name: "Junior AI Engineer" })).toBeVisible();
    } else await page.goto(path);
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
    expect(overflow).toBeLessThanOrEqual(0);
  });
}
