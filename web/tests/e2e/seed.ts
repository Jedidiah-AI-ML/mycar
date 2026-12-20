import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { join, resolve } from "node:path";
import type { Page } from "@playwright/test";

/** Written by scripts/web_seed.py (local test accounts on the throwaway autocare_web DB). */
export type Seed = {
  password: string;
  owner: string;
  viewer: string;
  admin: string;
  cars: Record<"corolla" | "camry", { id: string; device_id: string; device_token: string }>;
};

export function seed(): Seed {
  try {
    return JSON.parse(readFileSync(join(__dirname, ".seed.json"), "utf8"));
  } catch {
    throw new Error("No seed: run `uv run python ../scripts/web_seed.py` from backend/ first.");
  }
}

export const API = "http://127.0.0.1:8014";

export async function logIn(page: Page, email: string, password: string) {
  await page.goto("/login");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Log in" }).click();
  await page.waitForURL(/\/garage$/);
}

/** Straight to the API (not through the web app): admin setup and device uploads. */
export async function apiCall<T>(method: string, path: string, body?: unknown, token?: string): Promise<T> {
  const res = await fetch(API + path, {
    method,
    headers: { "Content-Type": "application/json", ...(token ? { Authorization: `Bearer ${token}` } : {}) },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!res.ok) throw new Error(`${method} ${path}: ${res.status} ${await res.text()}`);
  return (res.status === 204 ? undefined : await res.json()) as T;
}

export async function token(email: string, password: string): Promise<string> {
  return (await apiCall<{ access_token: string }>("POST", "/auth/login", { email, password })).access_token;
}

/** One device batch stamped "now", like the firmware sends while driving (ADR-006). */
/**
 * SQL on the local seeded DB (through the project's own compose service). Only for putting
 * back what a test changed that the API can't undo, e.g. re-opening an alert it resolved.
 */
export function sql(q: string): string {
  return execFileSync("docker", ["compose", "exec", "-T", "db", "psql", "-U", "autocare", "-d", "autocare_web", "-tAc", q], {
    cwd: resolve(__dirname, "../../.."),
    encoding: "utf8",
  }).trim();
}

type Ack = { ok: boolean; cmds: { id: number; type: string }[] };

/** `boot` + `trip` + `seq` is the batch key: keep boot and trip fixed within one test. */
export async function postLive(
  deviceToken: string,
  boot: number,
  trip: number,
  seq: number,
  v: { speed: number; rpm: number },
  ev: { t: number; type: string; [k: string]: unknown }[] = [],
): Promise<Ack> {
  const deviceId = deviceToken.split(".")[0];
  const now = Date.now();
  const body = {
    v: 1,
    device_id: deviceId,
    fw: "e2e",
    boot,
    trip,
    seq,
    t0: now - 2000,
    sent_at: now,
    s: {
      speed: [[0, v.speed - 1], [1000, v.speed]],
      rpm: [[0, v.rpm], [1000, v.rpm]],
      coolant: [[0, 91], [1000, 91]],
      batt_v: [[0, 14.1], [1000, 14.1]],
    },
    ev: [...(seq === 0 ? [{ t: 0, type: "trip_start" }] : []), ...ev],
  };
  return apiCall<Ack>("POST", "/ingest/freematics_one_plus/batches", body, deviceToken);
}
