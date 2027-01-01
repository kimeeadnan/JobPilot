import { expect, type Page, test } from "@playwright/test";

const PASSWORD = "correct horse battery";
const newEmail = () => `user${Date.now()}${Math.floor(Math.random() * 1e6)}@example.com`;

async function track(page: Page, company: string) {
  await page.goto("/tracker");
  await page.getByText("Add one by hand").click();
  await page.getByLabel("Company").fill(company);
  await page.getByLabel("Role").fill("Engineer");
  await page.getByRole("button", { name: "Add" }).click();
  await expect(page.getByRole("row", { name: new RegExp(company) })).toBeVisible();
}

async function enter(page: Page, email: string, password: string, button: "Create account" | "Log in") {
  await page.getByLabel("Email", { exact: true }).fill(email);
  await page.getByLabel("Password", { exact: true }).fill(password);
  await page.getByRole("button", { name: button, exact: true }).click();
}

test("guest signs up, keeps their list, and finds it on another device", async ({ page, browser }) => {
  const email = newEmail();
  await track(page, "Acme");
  await page.getByRole("link", { name: "Create an account" }).click();
  await enter(page, email, PASSWORD, "Create account");
  await expect(page.getByRole("row", { name: /Acme/ })).toBeVisible();
  await expect(page.getByText("You’re a guest")).toHaveCount(0);

  const phone = await (await browser.newContext({ viewport: { width: 360, height: 740 } })).newPage();
  await phone.goto("/login");
  await enter(phone, email, "wrong password", "Log in");
  await expect(phone.getByText("Wrong email or password.")).toBeVisible();
  await enter(phone, email, PASSWORD, "Log in");
  await expect(phone.getByRole("row", { name: /Acme/ })).toBeVisible();
  expect(await phone.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0);

  // Page scripts must not be able to read the login cookie.
  expect(await phone.evaluate(() => document.cookie)).toBe("");
});

test("logging out leaves nothing for the next person", async ({ page }) => {
  await page.goto("/login?new");
  await enter(page, newEmail(), PASSWORD, "Create account");
  await expect(page).toHaveURL(/tracker/);
  await track(page, "Private Co");

  await page.getByRole("link", { name: "Analyze" }).click();
  const cv = "Ali bin Abu. Skills: Python, torch, SQL, Git. AI Intern at Foo Corp. Built a RAG chatbot in Python for HR.";
  await page.locator("input[type=file]").setInputFiles({ name: "cv.txt", mimeType: "text/plain", buffer: Buffer.from(cv) });
  await expect(page.getByText("Ali bin Abu")).toBeVisible();

  await page.getByRole("link", { name: /@example.com/ }).click();
  await page.getByRole("button", { name: "Log out" }).click();
  await expect(page.getByRole("link", { name: "Log in" })).toBeVisible();
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Your resume" })).toBeVisible();
  await expect(page.getByText("Ali bin Abu")).toHaveCount(0);
  await page.goto("/tracker");
  await expect(page.getByText("Nothing here yet")).toBeVisible();
});

test("change password, then delete the account", async ({ page }) => {
  const email = newEmail();
  await page.goto("/login?new");
  await enter(page, email, PASSWORD, "Create account");
  await page.getByRole("link", { name: email }).click();

  await page.getByLabel("Current password").fill(PASSWORD);
  await page.getByLabel("New password").fill("a brand new password");
  await page.getByRole("button", { name: "Change password" }).click();
  await expect(page.getByText("Password changed.")).toBeVisible();

  await page.getByText("Delete account", { exact: true }).click();
  await page.getByLabel("Your password").fill("a brand new password");
  await page.getByRole("button", { name: "Delete my account" }).click();
  await expect(page).toHaveURL(/login/);
  await enter(page, email, "a brand new password", "Log in");
  await expect(page.getByText("Wrong email or password.")).toBeVisible();
});
