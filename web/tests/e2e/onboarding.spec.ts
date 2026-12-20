import { expect, test } from "@playwright/test";

const PASSWORD = "e2e-pass-123456"; // test-only account on the local database

test("sign up with consents, empty garage, log out, log back in", async ({ page, context }, info) => {
  test.slow(!!process.env.E2E_BASE_URL); // a sleeping Render API wakes in ~1 min
  const email = `e2e-${info.project.name}-${Date.now()}@example.com`;

  await page.goto("/");
  await page.getByRole("link", { name: "Create an account" }).click();

  // Consent first: nothing pre-ticked; Continue stays off until the required one is ticked.
  await expect(page.getByRole("heading", { name: "Before we start" })).toBeVisible();
  const boxes = page.getByRole("checkbox");
  await expect(boxes).toHaveCount(3);
  for (const b of await boxes.all()) await expect(b).not.toBeChecked();
  const cont = page.getByRole("button", { name: "Continue" });
  await expect(cont).toBeDisabled();
  await page.getByRole("checkbox", { name: /Process my car's data/ }).check();
  await page.getByRole("checkbox", { name: /Use my car's location/ }).check();
  await expect(cont).toBeEnabled();
  await cont.click();

  await page.getByLabel("Your name").fill("E2E Tester");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Create account" }).click();

  await expect(page).toHaveURL(/\/garage$/);
  await expect(page.getByRole("heading", { name: "E2E Tester's garage" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "No cars yet" })).toBeVisible();

  // The refresh token is an httpOnly cookie scoped to /api/auth; the page can't read it.
  const cookie = (await context.cookies()).find((c) => c.name === "ac_refresh");
  expect(cookie?.httpOnly).toBe(true);
  expect(cookie?.path).toBe("/api/auth");
  expect(await page.evaluate(() => document.cookie)).not.toContain("ac_refresh");

  // A reload keeps you signed in (silent refresh from the cookie).
  await page.reload();
  await expect(page.getByRole("heading", { name: "No cars yet" })).toBeVisible();

  await page.getByRole("button", { name: "Log out" }).click();
  await expect(page).toHaveURL(/\/login\?next=%2Fgarage$/); // and back to the garage after logging in
  await page.goto("/garage");
  await expect(page).toHaveURL(/\/login\?next=%2Fgarage$/); // and back to the garage after logging in // signed out for real: the cookie is gone

  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill("wrong-password-1");
  await page.getByRole("button", { name: "Log in" }).click();
  await expect(page.getByText("That email and password don't match.")).toBeVisible();
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Log in" }).click();
  await expect(page.getByRole("heading", { name: "No cars yet" })).toBeVisible();

  // Clean up: delete the test account through the same proxy (needed on live runs).
  const status = await page.evaluate(async () => {
    const h = { "X-AutoCare-Client": "web" };
    const t = await (await fetch("/api/auth/refresh", { method: "POST", headers: { ...h, "Content-Type": "application/json" }, body: "{}" })).json();
    return (await fetch("/api/me", { method: "DELETE", headers: { ...h, Authorization: `Bearer ${t.access_token}` } })).status;
  });
  expect(status).toBe(204);
});

test("the app is installable: manifest, icons and service worker are served", async ({ request }) => {
  const m = await (await request.get("/manifest.webmanifest")).json();
  expect(m.display).toBe("standalone");
  expect(m.icons.map((i: { sizes: string }) => i.sizes)).toEqual(["192x192", "512x512", "512x512"]);
  for (const i of m.icons) expect((await request.get(i.src)).ok()).toBe(true);
  const sw = await request.get("/sw.js");
  expect(sw.headers()["cache-control"]).toContain("no-cache");
  expect(await sw.text()).toContain('addEventListener("push"');
});
