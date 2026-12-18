import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { _reset, api, ApiError, config, ensureAwake, isSignedIn, login, refresh } from "../../lib/api";

type Call = { url: string; method: string; headers: Record<string, string>; body?: string };
let calls: Call[];
let script: Array<(c: Call) => Response | Promise<Response> | "network">;

const json = (status: number, body: unknown) =>
  new Response(status === 204 ? null : JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
const tokens = (t: string) => json(200, { access_token: t, refresh_token: null, token_type: "bearer", expires_in: 1800 });

let clock = 0;
beforeEach(() => {
  _reset();
  calls = [];
  script = [];
  clock = 1_000_000;
  config.now = () => clock;
  config.sleep = vi.fn(async (ms: number) => {
    clock += ms;
  });
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    const c: Call = { url, method: init.method ?? "GET", headers: init.headers as Record<string, string>, body: init.body as string };
    calls.push(c);
    const next = script.shift();
    if (!next) throw new Error(`unexpected ${c.method} ${url}`);
    const r = await next(c);
    if (r === "network") throw new TypeError("Failed to fetch");
    return r;
  });
});
afterEach(() => vi.unstubAllGlobals());

const health = () => json(200, { status: "ok" });

describe("api client", () => {
  it("marks every call as the web client and goes through the same-origin proxy", async () => {
    script = [() => json(200, [])];
    await api("/vehicles");
    expect(calls[0].url).toBe("/api/vehicles");
    expect(calls[0].headers["X-AutoCare-Client"]).toBe("web");
  });

  it("logs in, keeps the access token in memory and sends it", async () => {
    script = [health, () => tokens("A1"), () => json(200, [])];
    await login("a@x.com", "pw-1234567890");
    expect(isSignedIn()).toBe(true);
    await api("/vehicles");
    expect(calls[2].headers.Authorization).toBe("Bearer A1");
  });

  it("refreshes once on 401 and retries the request with the new token", async () => {
    script = [health, () => tokens("OLD"), () => json(401, { detail: "expired" }), () => tokens("NEW"), () => json(200, { ok: 1 })];
    await login("a@x.com", "pw");
    clock += 1000;
    expect(await api("/me")).toEqual({ ok: 1 });
    expect(calls.map((c) => `${c.method} ${c.url}`)).toEqual([
      "GET /api/health", "POST /api/auth/login", "GET /api/me", "POST /api/auth/refresh", "GET /api/me",
    ]);
    expect(calls[4].headers.Authorization).toBe("Bearer NEW");
  });

  it("signs out when the refresh is refused", async () => {
    script = [health, () => tokens("OLD"), () => json(401, {}), () => json(401, { detail: "reused" })];
    await login("a@x.com", "pw");
    await expect(api("/me")).rejects.toMatchObject({ status: 401 });
    expect(isSignedIn()).toBe(false);
  });

  it("shares one refresh between concurrent 401s (a rotated token must never be replayed)", async () => {
    script = [health, () => tokens("OLD"), () => json(401, {}), () => json(401, {}), () => tokens("NEW"), () => json(200, 1), () => json(200, 2)];
    await login("a@x.com", "pw");
    const [a, b] = await Promise.all([api("/a"), api("/b")]);
    expect([a, b]).toEqual([1, 2]);
    expect(calls.filter((c) => c.url === "/api/auth/refresh")).toHaveLength(1);
  });

  it("retries a GET with backoff while the server is waking up", async () => {
    script = [() => json(503, {}), () => "network", () => json(502, {}), () => json(200, { ok: true })];
    expect(await api("/vehicles")).toEqual({ ok: true });
    expect(config.sleep).toHaveBeenCalledTimes(3);
    expect(vi.mocked(config.sleep).mock.calls.map((c) => c[0])).toEqual([1000, 2000, 4000]);
  });

  it("gives up on a GET after the last backoff step", async () => {
    script = Array.from({ length: config.retryDelaysMs.length + 1 }, () => () => json(503, { detail: "down" }));
    await expect(api("/vehicles")).rejects.toMatchObject({ status: 503, detail: "down" });
  });

  it("never retries a write; it wakes the server with /health first instead", async () => {
    script = [() => json(503, {}), health, () => json(503, { detail: "busy" })];
    await expect(api("/vehicles", { method: "POST", body: {} })).rejects.toBeInstanceOf(ApiError);
    expect(calls.map((c) => `${c.method} ${c.url}`)).toEqual(["GET /api/health", "GET /api/health", "POST /api/vehicles"]);
  });

  it("skips the wake-up call while the server was heard from recently", async () => {
    script = [() => json(200, []), () => json(201, { id: 1 })];
    await api("/vehicles");
    clock += 60_000;
    await api("/vehicles", { method: "POST", body: {} });
    expect(calls.map((c) => c.url)).toEqual(["/api/vehicles", "/api/vehicles"]);
    clock += config.warmForMs;
    script = [health];
    await ensureAwake();
    expect(calls.at(-1)?.url).toBe("/api/health");
  });

  it("refresh() on page load: no cookie means signed out, without throwing", async () => {
    script = [health, () => json(401, { detail: "no token" })];
    expect(await refresh()).toBe(false);
    expect(isSignedIn()).toBe(false);
  });

  it("turns FastAPI validation errors into a readable message", async () => {
    script = [health, () => json(422, { detail: [{ msg: "String should have at least 10 characters" }] })];
    await expect(api("/auth/register", { method: "POST", body: {}, auth: false })).rejects.toMatchObject({
      status: 422,
      detail: "String should have at least 10 characters",
    });
  });

  it("reports no connection when the network is gone for a write", async () => {
    script = [health, () => "network"];
    await expect(api("/x", { method: "POST", body: {} })).rejects.toMatchObject({ status: 0 });
  });
});
