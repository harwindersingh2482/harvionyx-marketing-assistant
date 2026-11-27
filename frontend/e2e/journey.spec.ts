import { expect, test, type Page } from "@playwright/test";

// One full user journey through the real backend (demo data, no API keys):
// set up -> profile -> discover -> pick idea -> brief -> publish -> metrics -> every page renders.

const PASSWORD = "e2e-password-123"; // test-only value

test.describe.configure({ mode: "serial" });

const appAlert = (page: Page) => page.locator("[role=alert]:not(#__next-route-announcer__)");

async function noErrors(page: Page) {
  await expect(appAlert(page)).toHaveCount(0);
}

test("owner sets up, finds ideas, creates a brief, publishes and records results", async ({ page }) => {
  const consoleErrors: string[] = [];
  page.on("console", (m) => { if (m.type() === "error") consoleErrors.push(m.text()); });

  // First visit redirects to setup.
  await page.goto("/");
  await expect(page).toHaveURL(/\/login\/$/);
  await expect(page.getByRole("button", { name: "Create account" })).toBeVisible();
  await page.getByLabel("Your name", { exact: true }).fill("E2E Owner");
  await page.getByLabel("Brand or workspace name", { exact: true }).fill("Harvionyx");
  await page.getByLabel("Email", { exact: true }).fill("owner@example.com");
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await page.getByRole("button", { name: "Create account" }).click();

  // Profile.
  await expect(page).toHaveURL(/\/settings\/\?welcome=1/);
  await expect(page.getByText("Welcome!")).toBeVisible();
  await page.getByLabel("Niche", { exact: true }).fill("AI automation for small businesses");
  await page.getByLabel("Keywords", { exact: true }).fill("AI agents, automation, small business");
  await page.getByLabel("Website", { exact: true }).fill("https://harvionyx.com");
  await page.getByLabel("Countries", { exact: true }).fill("India");
  await page.getByRole("button", { name: "Save profile" }).click();
  await expect(appAlert(page)).toContainText("2-letter country code");
  await page.getByLabel("Countries", { exact: true }).fill("GLOBAL");
  await page.getByRole("button", { name: "Save profile" }).click();
  await expect(page.getByText("Saved", { exact: true })).toBeVisible();
  await expect(page.getByText("sample data").first()).toBeVisible();

  // Discovery from Home: shows step-by-step progress, then a plain summary.
  await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Home", exact: true }).click();
  await page.getByRole("button", { name: "Find new ideas now" }).click();
  await expect(page.getByText(/^Done\./)).toBeVisible({ timeout: 60_000 });
  const firstIdea = page.locator('a[href^="/ideas/?id="]').first();
  await expect(firstIdea).toBeVisible({ timeout: 60_000 });
  await noErrors(page);

  // Top 10 is ranked.
  await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Top 10 ideas", exact: true }).click();
  await expect(page.locator("ol > li").first()).toBeVisible(); // the list loads after the page opens
  const scores = await page.locator("ol > li").evaluateAll((items) =>
    items.map((li) => Number(li.querySelector(".text-lg")?.textContent ?? 0)));
  expect(scores.length).toBeGreaterThan(0);
  expect(scores.length).toBeLessThanOrEqual(10);
  expect([...scores].sort((a, b) => b - a)).toEqual(scores);

  // Add a manual idea, then create briefs for it.
  await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "All ideas", exact: true }).click();
  await page.getByRole("button", { name: "Add an idea" }).click();
  await page.getByLabel("Idea", { exact: true }).fill("How we cut onboarding time in half with AI agents");
  await page.getByLabel("LinkedIn", { exact: true }).check();
  await page.getByRole("button", { name: "Add and score" }).click();
  await expect(page.getByRole("heading", { name: "How we cut onboarding time in half with AI agents" })).toBeVisible();
  await expect(page.getByText("Score breakdown")).toBeVisible();
  await page.getByLabel("Instagram", { exact: true }).selectOption("carousel");
  await page.getByLabel("YouTube", { exact: true }).selectOption("short");
  await page.getByRole("button", { name: "Write 3 posts" }).click();

  // Several drafts were made, so the list of posts to publish opens. Open the LinkedIn one.
  await expect(page).toHaveURL(/\/actions\/$/);
  await page.locator('a[href^="/actions/?id="]', { hasText: "LinkedIn" }).first().click();

  // Brief view: edit the text, copy, tracking link.
  await expect(page).toHaveURL(/\/actions\/\?id=\d+/);
  await expect(page.getByText("Post text", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Edit text" }).click();
  await page.getByLabel("Main text", { exact: true }).fill("Our own words for this post.");
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByText("Your changes are saved.")).toBeVisible();
  await expect(page.locator("pre").first()).toContainText("Our own words for this post.");
  await expect(page.getByText(/utm_source=linkedin/).first()).toBeVisible();
  await expect(page.getByRole("button", { name: "Copy post" })).toBeVisible();

  // Wrong platform URL is rejected, right one publishes.
  await page.getByLabel("Post URL", { exact: true }).fill("https://www.instagram.com/p/abc/");
  await page.getByRole("button", { name: "Mark as published" }).click();
  await expect(appAlert(page)).toBeVisible();
  await page.getByLabel("Post URL", { exact: true }).fill("https://www.linkedin.com/feed/update/urn:li:activity:7000000000000000000/");
  await page.getByRole("button", { name: "Mark as published" }).click();
  await expect(page.getByText("Results for this post")).toBeVisible();

  // Manual metrics.
  await page.getByLabel("Views", { exact: true }).fill("1500");
  await page.getByLabel("Likes", { exact: true }).fill("90");
  await page.getByRole("button", { name: "Save numbers" }).click();
  await expect(page.locator("dd").first()).toHaveText("1.5K");

  // Pending list now has the two remaining actions.
  await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "To publish", exact: true }).click();
  await expect(page.locator('a[href^="/actions/?id="]')).toHaveCount(2);

  // Every other page renders without an error.
  for (const [nav, heading] of [
    ["Results", "Results"], ["Trends", "Trends"], ["Competitors", "Competitors"],
    ["What worked", "What worked"], ["Sales tracking", "Sales tracking"], ["Settings", "Settings"],
  ]) {
    await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: nav, exact: true }).click();
    await expect(page.getByRole("heading", { name: heading, exact: true })).toBeVisible();
    await noErrors(page);
  }
  await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Results", exact: true }).click();
  await expect(page.getByText("Weekly views")).toBeVisible();
  await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Competitors", exact: true }).click();
  await page.getByRole("button", { name: "Find competitors" }).click();
  await expect(page.locator('a[href^="/competitors/?id="]').first()).toBeVisible({ timeout: 60_000 });
  await page.locator('a[href^="/competitors/?id="]').first().click();
  await expect(page.getByText("← All competitors")).toBeVisible();
  await noErrors(page);
  await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Sales tracking", exact: true }).click();
  await expect(page.getByText("Website tracking (optional)")).toBeVisible();
  // The test app runs on 127.0.0.1, so the page explains instead of offering a snippet that cannot work.
  await expect(page.getByTestId("tracking-unreachable")).toBeVisible();
  await page.getByRole("button", { name: "Show the code anyway" }).click();
  await expect(page.locator("pre")).toContainText("/t/event");

  // API keys entered in Settings are saved locally and shown masked/marked as saved.
  await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Settings", exact: true }).click();
  await page.getByLabel("Your website", { exact: true }).fill("https://harvionyx.example");
  await page.getByRole("button", { name: "Save keys" }).click();
  await expect(page.getByText("Saved. Connections updated.")).toBeVisible();
  await expect(page.getByLabel("Your website", { exact: true })).toHaveAttribute("placeholder", "https://harvionyx.example");
  page.once("dialog", (d) => d.accept());
  await page.getByRole("button", { name: "Remove Your website" }).click();
  await expect(page.getByLabel("Your website", { exact: true })).toHaveAttribute("placeholder", "not set");
  await noErrors(page);

  // Sign out and back in.
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page).toHaveURL(/\/login\/$/);
  await page.getByLabel("Email", { exact: true }).fill("owner@example.com");
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "Home" })).toBeVisible();

  expect(consoleErrors.filter((e) => !/status of 4\d\d/.test(e))).toEqual([]);
});
