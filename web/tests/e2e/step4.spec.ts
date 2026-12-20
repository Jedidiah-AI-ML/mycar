import { expect, test, type Page } from "@playwright/test";
import { apiCall, logIn, seed, sql, token } from "./seed";

const S = seed();
const desktopOnly = () =>
  test.skip(
    test.info().project.name !== "desktop",
    "writes to shared seeded state",
  );

type AlertRow = { id: number; rule: string; subject: string; state: string };

async function alertsOf(carId: string): Promise<AlertRow[]> {
  const r = await apiCall<{ open: AlertRow[]; recently_resolved: AlertRow[] }>(
    "GET",
    `/vehicles/${carId}/alerts`,
    undefined,
    await token(S.owner, S.password),
  );
  return [...r.open, ...r.recently_resolved];
}

test("alerts: tiers, explanation and history; resolve with repair feedback", async ({
  page,
}) => {
  desktopOnly();
  // The Corolla's fuel-trim alert, re-opened if an earlier run resolved it.
  const a = (await alertsOf(S.cars.corolla.id)).find(
    (x) => x.subject === "ltft_b1",
  )!;
  sql(`DELETE FROM repair_feedback WHERE alert_id = ${a.id}`);
  sql(
    `UPDATE alerts SET state = 'open', resolved_at = NULL, resolved_by = NULL WHERE id = ${a.id}`,
  );

  await logIn(page, S.owner, S.password);
  await page.goto(`/cars/${S.cars.camry.id}/alerts`);
  await expect(
    page.getByRole("heading", { name: "Service soon" }),
  ).toBeVisible();
  await expect(
    page.getByRole("heading", { name: "Keep an eye on it" }),
  ).toBeVisible();

  await page.goto(`/cars/${S.cars.corolla.id}/alerts/${a.id}`);
  await expect(page.getByText("What to do now:")).toBeVisible();
  await expect(page.getByRole("list", { name: "Alert history" })).toContainText(
    "Opened",
  );
  const form = page.getByRole("form", { name: "Close this alert" });
  await form.getByLabel("Yes, it was fixed").check();
  await form.getByLabel("A mechanic did it").check();
  const firstChoice = form.locator('input[name="fixed"]').first();
  await firstChoice.check();
  await form
    .getByLabel("Anything else? (optional)")
    .fill("e2e: fixed a vacuum leak");
  await form.getByRole("button", { name: "Close alert" }).click();
  await expect(page.getByText("Resolved").first()).toBeVisible();
  await expect(page.getByTestId("repair")).toContainText("(by a mechanic)");
  await expect(page.getByTestId("repair")).toContainText(
    "e2e: fixed a vacuum leak",
  );
  await expect(form).toHaveCount(0);
  const row = sql(
    `SELECT went_to_mechanic, jsonb_array_length(fixed) FROM repair_feedback WHERE alert_id = ${a.id}`,
  );
  expect(row).toBe("t|1");
});

test("a push link (no car id) opens the alert, through login when signed out", async ({
  page,
}) => {
  const a = (await alertsOf(S.cars.camry.id)).find(
    (x) => x.subject === "charging_v_idle",
  )!;
  await page.goto(`/alerts/${a.id}`);
  await page.waitForURL(/\/login\?next=/);
  await page.getByLabel("Email").fill(S.owner);
  await page.getByLabel("Password").fill(S.password);
  await page.getByRole("button", { name: "Log in" }).click();
  await page.waitForURL(new RegExp(`/cars/${S.cars.camry.id}/alerts/${a.id}$`));
  await expect(
    page.getByRole("heading", { name: /Charging voltage/ }),
  ).toBeVisible();
});

test("viewer: sees alerts, reports and sharing, but can't change anything", async ({
  page,
}) => {
  const a = (await alertsOf(S.cars.camry.id)).find(
    (x) => x.subject === "charging_v_idle",
  )!;
  await logIn(page, S.viewer, S.password);
  await page.goto(`/cars/${S.cars.camry.id}/alerts/${a.id}`);
  await expect(page.getByText("What to do now:")).toBeVisible();
  await expect(
    page.getByRole("form", { name: "Close this alert" }),
  ).toHaveCount(0);
  await page.goto(`/cars/${S.cars.camry.id}/reports`);
  await expect(
    page.getByRole("heading", { name: "Quick Health Scan" }),
  ).toBeVisible();
  await expect(page.getByRole("button", { name: "Run a scan" })).toHaveCount(0);
  await expect(page.getByTestId("weekly").first()).toBeVisible();
  await page.goto(`/cars/${S.cars.camry.id}/sharing`);
  await expect(page.getByText("You're a viewer on this car")).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Leave this car" }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Make invite link" }),
  ).toHaveCount(0);
});

async function signUpFromInvite(page: Page, email: string) {
  await page
    .getByRole("button", { name: "Create an account to accept" })
    .click();
  await page.getByRole("checkbox", { name: /Process my car's data/ }).check();
  await page.getByRole("button", { name: "Continue" }).click();
  await page.getByLabel("Your name").fill("E2E Manager");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(S.password);
  await page.getByRole("button", { name: "Create account" }).click();
}

test("invite a manager by link; the manager can act but not manage people", async ({
  page,
  browser,
}) => {
  desktopOnly();
  await logIn(page, S.owner, S.password);
  await page.goto(`/cars/${S.cars.camry.id}/sharing`);
  await expect(page.getByTestId(`person-${S.viewer}`)).toBeVisible();
  await page.getByLabel("Invite role").selectOption("manager");
  await page.getByRole("button", { name: "Make invite link" }).click();
  const link = (await page.getByTestId("invite-link").innerText()).trim();
  expect(link).toMatch(/\/invite\/\S+$/);

  const email = `e2e-manager-${Date.now()}@example.com`;
  const ctx = await browser.newContext();
  const m = await ctx.newPage();
  try {
    await m.goto(link);
    await expect(
      m.getByText(
        /invited you to see Toyota Camry \(2007\) on AutoCare as a manager/,
      ),
    ).toBeVisible();
    await signUpFromInvite(m, email);
    await m.waitForURL(/\/invite\//); // back to the invite after signing up
    await m.getByRole("button", { name: "Accept invite" }).click();
    await m.waitForURL(new RegExp(`/cars/${S.cars.camry.id}$`));

    await m.goto(`/cars/${S.cars.camry.id}/reports`);
    await expect(
      m.getByRole("button", { name: /Run a scan|Scan in progress/ }),
    ).toBeVisible();
    await m.goto(`/cars/${S.cars.camry.id}/sharing`);
    await expect(m.getByTestId(`person-${email}`)).toContainText("(you)");
    await expect(m.getByRole("combobox")).toHaveCount(0); // no role changes
    await expect(
      m.getByRole("button", { name: "Make invite link" }),
    ).toHaveCount(0);

    // The used link can't be used again.
    await m.goto(link);
    await expect(
      m.getByText("This invite has already been used."),
    ).toBeVisible();
  } finally {
    await token(email, S.password)
      .then((t) => apiCall("DELETE", "/me", undefined, t))
      .catch(() => {}); // no account if sign-up never happened
    await ctx.close();
  }
});

test("settings: notification preferences, the test message, consents, export", async ({
  page,
}) => {
  desktopOnly(); // one test message a minute per person
  await logIn(page, S.owner, S.password);
  await page.getByRole("link", { name: "Settings" }).click();
  await expect(
    page.getByText(
      "urgent alert reaches a driver quickly only if they installed the app",
    ),
  ).toBeVisible();

  const form = page.getByRole("form", { name: "Notification settings" });
  await form.getByLabel("Push me for").selectOption("watch");
  await form.getByLabel("Quiet from").fill("23:00");
  await form.getByRole("button", { name: "Save" }).click();
  await expect(form.getByText("Saved")).toBeVisible();
  await page.reload();
  await expect(
    page
      .getByRole("form", { name: "Notification settings" })
      .getByLabel("Quiet from"),
  ).toHaveValue("23:00");
  await page
    .getByRole("form", { name: "Notification settings" })
    .getByLabel("Push me for")
    .selectOption("service_soon");
  await page
    .getByRole("form", { name: "Notification settings" })
    .getByRole("button", { name: "Save" })
    .click();

  // Browser tests run with no email or push keys, so both say "not set up".
  await page.getByRole("button", { name: "Send me a test" }).click();
  await expect(page.getByTestId("test-result")).toHaveText(
    /Push: not set up · Email: not set up|One test a minute/,
  );

  const loc = page.getByTestId("consent-location");
  await loc.getByRole("button", { name: "Withdraw" }).click();
  await loc.getByRole("button", { name: "Agree" }).click();
  await expect(loc.getByRole("button", { name: "Withdraw" })).toBeVisible();
  await expect(page.getByTestId("consent-service_processing")).toContainText(
    "Required",
  );

  const download = page.waitForEvent("download");
  await page
    .getByRole("button", {
      name: "Download everything AutoCare holds about you",
    })
    .click();
  expect((await download).suggestedFilename()).toBe("autocare-my-data.json");
});

test("admin page: admins see the overview, others are refused", async ({
  page,
}) => {
  await logIn(page, S.admin, S.password);
  await page.goto("/admin");
  await expect(page.getByTestId("llm-spend")).toContainText("$");
  await expect(
    page.getByRole("cell", { name: S.cars.corolla.device_id }),
  ).toBeVisible();
  await page.goto("/garage");
  await page.getByRole("button", { name: "Log out" }).click();
  await page.waitForURL(/\/login/);
  await logIn(page, S.owner, S.password);
  await page.goto("/admin");
  await expect(
    page.getByText("This page is for AutoCare admins."),
  ).toBeVisible();
});
