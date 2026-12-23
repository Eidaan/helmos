import { expect, test } from "@playwright/test";

/* Signing in the way it works in a browser: a cookie no script can read, a list of devices, and a
   sign-out that ends the session on the server. The pages must also run under their content policy. */

test("sign in, see the devices and the background jobs, sign out", async ({ page, context }) => {
  test.setTimeout(60_000);
  const blocked: string[] = [];
  page.on("console", (m) => {
    if (/content security policy/i.test(m.text())) blocked.push(m.text());
  });
  page.on("pageerror", (e) => {
    throw new Error(`The page broke: ${e.message}`);
  });

  await page.goto("/login");
  await page.getByLabel("Email").fill("vikram@saffronlane.example");
  await page.locator('input[type="password"]').fill("helmos-demo-2026");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Inbox" })).toBeVisible();

  const session = (await context.cookies()).filter((c) => c.httpOnly);
  expect(session, "one session cookie, hidden from scripts").toHaveLength(1);
  const readable = await page.evaluate(() => JSON.stringify(localStorage) + document.cookie);
  expect(readable).not.toContain(session[0].value);

  await page.goto("/account");
  await expect(page.getByText("This device")).toBeVisible();
  await page.screenshot({ path: `e2e/shots/${test.info().project.name}-account.png` });

  await page.goto("/setup/jobs");
  await expect(page.getByText("Nothing has failed")).toBeVisible();
  await page.getByRole("tab", { name: "All" }).or(page.getByRole("button", { name: "All", exact: true })).first().click();
  await page.waitForTimeout(500);
  await page.screenshot({ path: `e2e/shots/${test.info().project.name}-jobs.png` });
  const over = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(over, "the page scrolls sideways").toBeLessThanOrEqual(1);

  await page.goto("/account");
  await page.getByRole("button", { name: "Sign out", exact: true }).first().click();
  await expect(page).toHaveURL(/\/(login|welcome)/);
  // The old cookie is worth nothing now, even to someone who kept a copy of it.
  await context.addCookies(session);
  await page.goto("/account");
  await expect(page).toHaveURL(/\/(login|welcome)/);
  expect(blocked).toEqual([]);
});
