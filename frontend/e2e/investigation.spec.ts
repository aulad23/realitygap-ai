import { expect, test, type Page } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";

const API_BASE = process.env.API_BASE ?? "http://localhost:8010/api/v1";
const SHOTS = path.join(__dirname, "screenshots");
const FIXTURES = path.join(__dirname, "fixtures");

async function shot(page: Page, name: string) {
  await page.screenshot({ path: path.join(SHOTS, `${name}.png`), fullPage: true });
}

/** The product must never present a verdict badge such as TRUE / FALSE. */
async function expectNoVerdictBadges(page: Page) {
  const text = await page.locator("body").evaluate((el) => el.textContent ?? "");
  expect(text).not.toMatch(/\b(?:FALSE|TRUE)\b/);
  await expect(page.getByText(/^\s*(true|false)\s*$/i)).toHaveCount(0);
}

test.describe.configure({ mode: "serial" });

let findingUrl = "";
let investigationUrl = "";

test("landing page loads", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1 })).toContainText("Find where your sources disagree");
  await expect(page.getByRole("link", { name: "Start an investigation" })).toBeVisible();
  await expectNoVerdictBadges(page);
  await shot(page, "01-landing");
});

test("dashboard shows the empty state when there are no investigations", async ({ page, request }) => {
  const res = await request.get(`${API_BASE}/investigations?limit=1`);
  expect(res.ok()).toBeTruthy();
  const { total } = (await res.json()) as { total: number };
  await page.goto("/investigations");
  await expect(page.getByRole("heading", { name: "Investigations", level: 1 })).toBeVisible();
  if (total === 0) {
    await expect(page.getByText("No investigations yet")).toBeVisible();
    await expect(page.getByRole("link", { name: "Create your first investigation" })).toBeVisible();
    await shot(page, "02-dashboard-empty");
  } else {
    // Re-run against a non-empty database: the list must render instead.
    await expect(page.getByRole("link", { name: "New investigation" })).toBeVisible();
    test.info().annotations.push({ type: "note", description: "database not empty; empty state not asserted" });
  }
});

test("validation: fewer than two sources shows a message and blocks submit", async ({ page }) => {
  await page.goto("/investigations/new");
  await page.getByLabel(/^Title/).fill("Too few sources");
  await page.getByLabel(/^Topic/).fill("Model X");
  await expect(page.getByText("Add at least 2 sources (URLs or PDFs).")).toBeVisible();
  await expect(page.getByRole("button", { name: "Create investigation" })).toBeDisabled();

  await page.getByLabel("Choose PDF files").setInputFiles(path.join(FIXTURES, "model-x-specs.pdf"));
  await expect(page.getByText("Add at least 2 sources (URLs or PDFs).")).toBeVisible();
  await expect(page.getByRole("button", { name: "Create investigation" })).toBeDisabled();
  await shot(page, "03-new-validation");
});

test("error path: an unsafe URL shows the API error to the user", async ({ page }) => {
  await page.goto("/investigations/new");
  await page.getByLabel(/^Title/).fill("Unsafe URL");
  await page.getByLabel(/^Topic/).fill("Model X");
  await page.getByLabel("Source URL 1").fill("http://127.0.0.1/");
  await page.getByLabel("Source URL 2").fill("https://example.com/page");
  const submit = page.getByRole("button", { name: "Create investigation" });
  await expect(submit).toBeEnabled();
  await submit.click();

  const alert = page.getByRole("alert").filter({ hasText: "Adding source URLs failed" });
  await expect(alert).toBeVisible();
  // The message comes from the API; it must be shown, not swallowed.
  await expect(alert).toContainText(/Code:\s*\S+/);
  await expect(alert.locator("p").nth(1)).not.toHaveText("");
  await expect(page).toHaveURL(/\/investigations\/new$/);
  await expect(page.getByRole("button", { name: "Retry" })).toBeVisible();
  await shot(page, "04-new-unsafe-url");

  // The rejected URL must be correctable, and Retry must then continue the same submission.
  const badUrl = page.getByLabel("Source URL 1");
  await expect(badUrl).toBeEditable();
  await badUrl.fill("https://example.org/other");
  await page.getByRole("button", { name: "Retry" }).click();
  await page.waitForURL(/\/investigations\/[0-9a-f-]{36}$/);
  await expect(page.getByRole("heading", { level: 1, name: "Unsafe URL" })).toBeVisible();
});

test("create investigation with two PDFs, run it, and review the findings", async ({ page }) => {
  await page.goto("/investigations/new");
  await page.getByLabel(/^Title/).fill("Model X specs");
  await page.getByLabel(/^Topic/).fill("Model X");
  await page
    .getByLabel("Choose PDF files")
    .setInputFiles([path.join(FIXTURES, "model-x-specs.pdf"), path.join(FIXTURES, "model-x-review.pdf")]);
  await expect(page.getByText("model-x-specs.pdf", { exact: false }).first()).toBeVisible();
  await expect(page.getByText("2 of 5 used")).toBeVisible();
  await shot(page, "05-new-filled");

  await page.getByRole("button", { name: "Create investigation" }).click();
  await page.waitForURL(/\/investigations\/[0-9a-f-]{36}$/);
  investigationUrl = page.url();
  await expect(page.getByRole("heading", { level: 1, name: "Model X specs" })).toBeVisible();
  await expect(page.getByText("2 sources", { exact: true })).toBeVisible();

  await page.getByRole("button", { name: "Run investigation" }).click();
  // Job completion is shown in the UI.
  await expect(page.getByText("Succeeded", { exact: true })).toBeVisible({ timeout: 90_000 });
  await expect(page.getByText("Latest analysis run")).toBeVisible();
  await expect(page.getByRole("button", { name: "Run again" })).toBeEnabled();

  // Conflict finding: labelled as a potential conflict, with both values.
  const conflict = page.getByRole("listitem").filter({ hasText: "Potential conflict" }).filter({ hasText: /battery/i });
  await expect(conflict).toBeVisible();
  await expect(conflict).toContainText("4,800 mAh");
  await expect(conflict).toContainText("5,000 mAh");
  await expect(conflict).toContainText("Human review required");
  // Consistent weight finding.
  const weight = page.getByRole("listitem").filter({ hasText: "Consistent" }).filter({ hasText: /weight/i });
  await expect(weight).toBeVisible();
  await expectNoVerdictBadges(page);
  await shot(page, "06-investigation-findings");

  // Claims tab lists the extracted claims.
  await page.getByRole("tab", { name: "Claims" }).click();
  await expect(page.getByText(/\d+ claims extracted/)).toBeVisible();
  await page.getByRole("tab", { name: "Findings" }).click();

  // Finding detail with evidence excerpts.
  await conflict.getByRole("link").click();
  await page.waitForURL(/\/findings\/[0-9a-f-]{36}$/);
  findingUrl = page.url();
  await expect(page.getByText("This is a potential conflict, not a verdict.")).toBeVisible();
  const evidence = page.locator("blockquote");
  await expect(evidence.filter({ hasText: "4,800 mAh battery" })).toBeVisible();
  await expect(evidence.filter({ hasText: "5,000 mAh battery" })).toBeVisible();
  await expect(page.getByText("Model X Specifications").first()).toBeVisible();
  await expect(page.getByText("Model X Review").first()).toBeVisible();
  await expectNoVerdictBadges(page);
  await expect(page.getByRole("link", { name: "Investigation", exact: true })).toHaveAttribute("href", investigationUrl.replace(/^https?:\/\/[^/]+/, ""));
  await shot(page, "07-finding-detail");

  // Review note.
  await page.getByLabel("Add note only").check();
  await page.getByLabel(/^Note/).fill("Spec sheet is older than the review; check model revision.");
  await page.getByRole("button", { name: "Save review" }).click();
  await expect(page.getByText("Review saved.")).toBeVisible();
  const history = page.getByRole("listitem").filter({ hasText: "Spec sheet is older than the review" });
  await expect(history).toBeVisible();
  await expect(history).toContainText("Note");
  await shot(page, "08-finding-reviewed");
});

test("report page shows summary counts and downloads JSON", async ({ page }) => {
  test.skip(!investigationUrl, "requires the previous test");
  await page.goto(`${investigationUrl}/report`);
  await expect(page.getByRole("heading", { level: 1 })).toContainText("Report: Model X specs");
  await expect(page.getByText("2 sources analyzed")).toBeVisible();
  await expect(page.getByText(/\d+ claims extracted, 2 findings\./)).toBeVisible();
  await expect(page.getByText("1 potential conflict requires human review.")).toBeVisible();
  const summary = page.locator("dl").filter({ hasText: "Potential conflict" }).first();
  const countFor = async (label: string) =>
    (
      await summary
        .locator("div", { has: page.getByText(label, { exact: true }) })
        .first()
        .locator("dd")
        .innerText()
    ).trim();
  expect(await countFor("Potential conflict")).toBe("1");
  expect(await countFor("Consistent")).toBe("1");
  expect(await countFor("Not comparable")).toBe("0");
  await expectNoVerdictBadges(page);
  await shot(page, "09-report");

  const [download] = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("button", { name: "Download JSON" }).click(),
  ]);
  expect(download.suggestedFilename()).toMatch(/^realitygap-report-.*\.json$/);
  const file = await download.path();
  const parsed = JSON.parse(fs.readFileSync(file, "utf8"));
  expect(parsed.summary.by_classification.conflict).toBe(1);
  expect(parsed.findings).toHaveLength(2);
  expect(parsed.disclaimer).toBeTruthy();
});

test("dashboard lists the investigation", async ({ page }) => {
  test.skip(!investigationUrl, "requires the previous test");
  await page.goto("/investigations");
  const row = page.getByRole("listitem").filter({ hasText: "Model X specs" }).first();
  await expect(row).toBeVisible();
  await expect(row).toContainText("Potential conflict");
  await expectNoVerdictBadges(page);
  await shot(page, "10-dashboard");
});

test("mobile layout (390px) for the investigation, finding and report pages", async ({ browser }) => {
  test.skip(!investigationUrl || !findingUrl, "requires the previous test");
  const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2 });
  const page = await ctx.newPage();
  for (const [name, url] of [
    ["11-mobile-investigation", investigationUrl],
    ["12-mobile-finding", findingUrl],
    ["13-mobile-report", `${investigationUrl}/report`],
  ] as const) {
    await page.goto(url);
    await expect(page.getByRole("heading").first()).toBeVisible();
    await page.waitForLoadState("networkidle");
    // No horizontal page scroll.
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    expect(overflow, `${name} overflows horizontally by ${overflow}px`).toBeLessThanOrEqual(0);
    await shot(page, name);
  }
  await ctx.close();
});
