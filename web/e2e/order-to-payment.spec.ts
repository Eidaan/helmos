import { expect, test, type Page } from "@playwright/test";

/*
  One order from Mansi's email to her money in the bank, the way a new person does it: only the
  buttons on the screen, on a desktop and on a phone.
*/

let shot = 0;
async function picture(page: Page, name: string) {
  const n = String(++shot).padStart(2, "0");
  await page.waitForTimeout(400); // let sheets and toasts settle
  await page.screenshot({ path: `e2e/shots/${test.info().project.name}-${n}-${name}.png` });
}

/** Nothing may be wider than the screen: a phone must not scroll sideways. */
async function fits(page: Page) {
  const over = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(over, "the page scrolls sideways").toBeLessThanOrEqual(1);
}

async function openDemo(page: Page) {
  await page.goto("/welcome");
  await page.getByRole("button", { name: "Try the demo" }).last().click();
  await expect(page.getByRole("heading", { name: "Inbox" })).toBeVisible();
}

const tour = (page: Page) => page.getByRole("complementary", { name: "Guided tour" });
const stands = (page: Page) => page.getByRole("region", { name: "Where this order stands" });

test.beforeEach(({ page }) => {
  shot = 0;
  page.on("pageerror", (e) => {
    throw new Error(`The page broke: ${e.message}`);
  });
});

test("the guided tour takes one order from email to payment", async ({ page }) => {
  await openDemo(page);
  await expect(tour(page)).toContainText("Follow one order to its payment");
  await picture(page, "invite");
  await tour(page).getByRole("button", { name: "Start the tour" }).click();

  await expect(tour(page)).toContainText("Step 1 of 7");
  await tour(page).getByRole("button", { name: "Read her email" }).click();

  await expect(tour(page)).toContainText("Step 2 of 7");
  await expect(page.getByRole("heading", { name: /Confirm order .* from Mansi Tea House/ })).toBeVisible();
  await expect(page.getByText("₹2,520.00").filter({ visible: true }).first()).toBeVisible();
  await picture(page, "approve-order");
  await fits(page);
  await page.getByRole("button", { name: "Approve", exact: true }).click();

  await expect(tour(page)).toContainText("Step 3 of 7");
  await picture(page, "approved");
  // The message says what happened without covering the next item's buttons.
  await expect(page.getByText(/^Order SO\/.* confirmed$/)).toBeVisible();
  const approveNext = page.getByRole("button", { name: "Approve", exact: true });
  if (await approveNext.isVisible()) await approveNext.click({ trial: true });
  await tour(page).getByRole("button", { name: "Take me there" }).click();
  await expect(stands(page)).toContainText("Next: Send the goods");
  await picture(page, "order");
  await fits(page);
  await stands(page).getByRole("button", { name: "Send the goods" }).click();
  await picture(page, "send-sheet");
  await page.getByRole("dialog").getByRole("button", { name: "Send goods" }).click();

  await expect(tour(page)).toContainText("Step 4 of 7");
  await expect(stands(page)).toContainText("₹1,500.00");
  await expect(stands(page)).toContainText("Loss so far");
  await expect(page.getByRole("heading", { name: /^SO\/.* Invoice to be made$/ })).toBeVisible();
  await expect(page.getByText(/^Delivery DN\//)).toBeVisible(); // the linked papers follow without a reload
  await picture(page, "sent");
  await stands(page).getByRole("button", { name: "Make the invoice" }).click();
  await expect(page.getByRole("dialog")).toContainText("₹2,520.00");
  await picture(page, "invoice-sheet");
  await page.getByRole("dialog").getByRole("button", { name: "Make the invoice" }).click();

  await expect(tour(page)).toContainText("Step 5 of 7");
  await expect(page).toHaveURL(/\/sales\/invoices\//);
  await expect(stands(page)).toContainText("₹900.00");
  await picture(page, "invoice");
  await fits(page);
  await stands(page).getByRole("button", { name: "Get the number" }).click();
  await expect(page.getByRole("dialog")).toContainText("test portal");
  await picture(page, "einvoice-sheet");
  await page.getByRole("dialog").getByRole("button", { name: "Get the number" }).click();

  await expect(tour(page)).toContainText("Step 6 of 7");
  await expect(stands(page)).toContainText("Next: Wait for ₹2,520");
  await picture(page, "waiting");
  await tour(page)
    .getByRole("button", { name: /Put ₹2,520\.00 in the bank/ })
    .click();

  await expect(tour(page)).toContainText("Step 7 of 7");
  await tour(page).getByRole("button", { name: "Take me there" }).click();
  await expect(page.getByRole("heading", { name: /Record ₹2,520 received from Mansi Tea House/ })).toBeVisible();
  await expect(page.getByText(/The bank line names invoice SI\//)).toBeVisible();
  await expect(page.getByRole("link", { name: /^Invoice SI\// })).toBeVisible(); // a name, not an id
  await picture(page, "approve-payment");
  await page.getByRole("button", { name: "Approve", exact: true }).click();

  await expect(tour(page)).toContainText("Done: from her email to money in the bank");
  await expect(tour(page)).toContainText("₹120.00");
  await expect(tour(page)).toContainText("you earned ₹900.00");
  await picture(page, "done");
  await fits(page);
  await tour(page)
    .getByRole("button", { name: /See this month/ })
    .click();
  await expect(page).toHaveURL(/\/books\?tab=statements/);
  await expect(tour(page)).toHaveCount(0);
  await picture(page, "accounts");
});

test("an order works without the tour, from a pasted email to a payment typed in", async ({ page }) => {
  await openDemo(page);
  await tour(page).getByRole("button", { name: "Put the tour away" }).click();
  await expect(tour(page)).toHaveCount(0);

  await page.goto("/sales");
  await picture(page, "orders");
  await fits(page);
  // What each order waits for and what it is worth are on the screen, not off its edge.
  const row = page.getByRole("row").filter({ hasText: "SO/" }).first();
  await expect(row.getByText(/^₹/).filter({ visible: true }).first()).toBeInViewport({ ratio: 1 });
  await expect(row.getByText(/Done|Your approval|to be sent|to be made|to come/).filter({ visible: true }).first()).toBeInViewport({ ratio: 1 });
  await page.getByRole("button", { name: "From an email" }).click();
  await page.getByRole("button", { name: "Fill in a sample email" }).click();
  await picture(page, "email-sheet");
  await page.getByRole("button", { name: "Read the email" }).click();
  await expect(page.getByRole("dialog")).toContainText(/Order SO\/.* is prepared/);
  await page.getByRole("link", { name: "Check and approve" }).click();
  await page.getByRole("button", { name: "Approve", exact: true }).click();
  await page.getByRole("link", { name: "Open the order" }).click();

  await stands(page).getByRole("button", { name: "Send the goods" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Send goods" }).click();
  await stands(page).getByRole("button", { name: "Make the invoice" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Make the invoice" }).click();
  await stands(page).getByRole("button", { name: "Get the number" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Get the number" }).click();
  await stands(page).getByRole("button", { name: "Enter it yourself" }).click();
  await expect(page.getByRole("dialog")).toContainText("This pays invoice");
  await picture(page, "payment-sheet");
  await page.getByRole("dialog").getByRole("button", { name: "Record payment" }).click();
  await expect(stands(page)).toContainText("Finished");
  await picture(page, "finished");
});
