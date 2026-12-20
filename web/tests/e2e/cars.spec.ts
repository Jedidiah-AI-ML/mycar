import { expect, test } from "@playwright/test";
import { apiCall, logIn, postLive, seed, token } from "./seed";

const S = seed();

test.describe("car screens on seeded data", () => {
  test.beforeEach(async ({ page }) => logIn(page, S.owner, S.password));

  test("garage puts the car with a problem first", async ({ page }) => {
    const cards = page.locator("main ul > li");
    await expect(cards).toHaveCount(await cards.count()); // settle
    await expect(cards.first()).toContainText("Family Camry");
    await expect(cards.first()).not.toContainText("No open alerts");
    await expect(page.getByText("Daily Corolla")).toBeVisible();
    await expect(page.getByText("Most urgent first.")).toBeVisible();
  });

  test("overview: status tiles, score with deductions, latest trip, device", async ({
    page,
  }) => {
    await page.goto(`/cars/${S.cars.camry.id}`);
    await expect(
      page.getByRole("heading", { name: "Family Camry" }),
    ).toBeVisible();
    await expect(page.getByTestId("tile-charging")).not.toContainText(
      "No data yet",
    );
    await expect(page.getByTestId("tile-charging")).not.toContainText("Normal");
    const score = Number(await page.getByTestId("score").innerText());
    expect(score).toBeLessThan(100);
    await expect(page.getByText(/−\d+/).first()).toBeVisible(); // a deduction with its points
    await expect(
      page.getByRole("heading", { name: "Latest trip" }),
    ).toBeVisible();
    await expect(page.getByRole("heading", { name: "Parked" })).toBeVisible();
  });

  test("health: indicators with this car's usual band and a plain label", async ({
    page,
  }) => {
    await page.goto(`/cars/${S.cars.camry.id}/health`);
    const charging = page.getByTestId("indicator-charging_v_idle");
    await expect(charging).toBeVisible();
    await expect(charging).not.toContainText("Normal for this car");
    await expect(
      charging.getByRole("img", { name: /over recent trips/ }),
    ).toBeVisible();
    await page.goto(`/cars/${S.cars.corolla.id}/health`);
    await expect(page.getByTestId("indicator-charging_v_idle")).toContainText(
      /Normal for this car|Still learning/,
    );
  });

  test("fault codes: the developing fault's code, with its explanation", async ({
    page,
  }) => {
    await page.goto(`/cars/${S.cars.camry.id}/codes`);
    await expect(page.getByTestId("code-P0128").first()).toBeVisible();
    await expect(page.getByTestId("code-P0128").first()).toContainText(
      "What to do now:",
    );
    await page.goto(`/cars/${S.cars.corolla.id}/codes`);
    await expect(
      page.getByRole("heading", { name: "No fault codes" }),
    ).toBeVisible();
  });

  test("maintenance: due items, mark one done, it shows in the history", async ({
    page,
  }) => {
    await page.goto(`/cars/${S.cars.corolla.id}/maintenance`);
    await expect(page.getByTestId("odometer")).toContainText("km");
    await expect(page.getByTestId("item-engine_oil")).toContainText(
      "Last done",
    );
    const item = page.getByTestId("item-cabin_filter");
    await item.getByRole("button", { name: "Mark done" }).click();
    await item.getByLabel("Notes (optional)").fill("e2e cabin filter");
    await item.getByRole("button", { name: "Save" }).click();
    await expect(item).toContainText("OK");
    await expect(
      page.getByRole("list", { name: "Service history" }),
    ).toContainText("e2e cabin filter");
  });
});

// One at a time: the live and scan tests both upload as the Corolla's device.
test.describe("live, scan and claim (desktop only: they write to shared seeded devices)", () => {
  test.describe.configure({ mode: "serial" });
  const desktopOnly = () =>
    test.skip(
      test.info().project.name !== "desktop",
      "writes to shared seeded devices",
    );

  test("live status updates during a simulated trip", async ({ page }) => {
    desktopOnly();
    const boot = 900_000 + (Math.floor(Date.now() / 1000) % 90_000);
    const dev = S.cars.corolla.device_token;
    await postLive(dev, boot, 1, 0, { speed: 52, rpm: 2100 });
    await logIn(page, S.owner, S.password);
    await page.goto(`/cars/${S.cars.corolla.id}`);
    await expect(
      page.getByRole("heading", { name: "Driving now" }),
    ).toBeVisible();
    await expect(page.getByTestId("live-speed")).toContainText("52");
    await postLive(dev, boot, 1, 1, { speed: 67, rpm: 2600 });
    await expect(page.getByTestId("live-speed")).toContainText("67", {
      timeout: 15_000,
    }); // 5 s poll
    await expect(page.getByTestId("live-rpm")).toContainText("2600");
  });

  test("add a car, then claim its device", async ({ page }) => {
    desktopOnly();
    const owner = await token(S.owner, S.password);
    // A failed earlier run may have left its car behind.
    for (const v of await apiCall<{ id: string; nickname: string | null }[]>(
      "GET",
      "/vehicles",
      undefined,
      owner,
    ))
      if (v.nickname === "E2E Accord")
        await apiCall("DELETE", `/vehicles/${v.id}`, undefined, owner);
    const admin = await token(S.admin, S.password);
    const dev = await apiCall<{ id: string; claim_code: string }>(
      "POST",
      "/admin/devices",
      {},
      admin,
    );
    await logIn(page, S.owner, S.password);
    await page.getByRole("link", { name: "+ Add another car" }).click();
    await page.getByLabel("Make").fill("Honda");
    await page.getByLabel("Model").fill("Accord");
    await page.getByLabel("Year").fill("2008");
    await page.getByLabel("Engine size (litres)").fill("2.4");
    await page.getByLabel("Nickname (optional)").fill("E2E Accord");
    await page.getByLabel("Odometer today (km)").fill("180000");
    await page.getByRole("button", { name: "Continue" }).click();
    await expect(
      page.getByRole("heading", { name: "When was each item last done?" }),
    ).toBeVisible();
    await page
      .getByRole("group", { name: "Engine oil and filter" })
      .getByLabel("Date")
      .fill("2026-10-01");
    await page.getByRole("button", { name: "Continue to the device" }).click();

    await expect(
      page.getByRole("heading", { name: "Claim your device" }),
    ).toBeVisible();
    await page.getByLabel("Device ID").fill(dev.id);
    await page.getByLabel("Claim code").fill("wrong-code");
    await page.getByRole("button", { name: "Claim device" }).click();
    await expect(
      page.getByText("That device ID and claim code don't match."),
    ).toBeVisible();
    await page.getByLabel("Claim code").fill(dev.claim_code);
    await page.getByRole("button", { name: "Claim device" }).click();
    await expect(
      page.getByRole("heading", { name: `Device ${dev.id}` }),
    ).toBeVisible();

    const carId = page.url().split("/cars/")[1].split("/")[0];
    await page.goto(`/cars/${carId}/maintenance`);
    await expect(page.getByTestId("item-engine_oil")).toContainText(
      "Last done 1 Oct 2026",
    );
    // Tidy up so the seeded garage stays the same between runs.
    await apiCall("DELETE", `/vehicles/${carId}`, undefined, owner);
  });

  test("Quick Health Scan: queued, picked up on the next upload, then the report", async ({
    page,
  }) => {
    desktopOnly();
    const dev = S.cars.corolla.device_token;
    const boot = 800_000 + (Math.floor(Date.now() / 1000) % 90_000);
    await logIn(page, S.owner, S.password);
    await page.goto(`/cars/${S.cars.corolla.id}/reports`);
    const button = page.getByRole("button", {
      name: /Run a scan|Scan in progress/,
    });
    await expect(button).toBeVisible();
    if ((await button.innerText()) === "Run a scan") await button.click(); // else an earlier one waits
    await expect(page.getByTestId("scan-status")).toContainText(
      "runs on the next drive",
    );

    const ack = await postLive(dev, boot, 1, 0, { speed: 0, rpm: 800 });
    const cmd = ack.cmds.find((c) => c.type === "health_scan");
    expect(cmd, "the scan rides on the upload's acknowledgement").toBeTruthy();
    await postLive(dev, boot, 1, 1, { speed: 0, rpm: 800 }, [
      { t: 500, type: "cmd_result", command_id: cmd!.id, status: "done" },
    ]);

    await expect(page.getByTestId("scan-report")).toBeVisible({
      timeout: 15_000,
    }); // 5 s poll
    await expect(page.getByTestId("scan-report")).toContainText("Battery");
    await expect(page.getByTestId("scan-status")).toContainText("Done");
  });
});

test("a viewer sees the shared car but can't change it", async ({ page }) => {
  await logIn(page, S.viewer, S.password);
  await expect(page.getByText("Family Camry")).toBeVisible();
  await expect(page.getByText("Daily Corolla")).toHaveCount(0);
  await page.goto(`/cars/${S.cars.camry.id}/maintenance`);
  await expect(page.getByTestId("item-engine_oil")).toBeVisible();
  await expect(page.getByRole("button", { name: "Mark done" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Correct it" })).toHaveCount(0);
  await page.goto(`/cars/${S.cars.corolla.id}`);
  await expect(
    page.getByText("This car doesn't exist or isn't shared with you."),
  ).toBeVisible();
});
