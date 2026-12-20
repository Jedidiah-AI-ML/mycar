"use client";

import { useEffect, useState, type FormEvent } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { api, logout, type Schemas } from "@/lib/api";
import { useApi } from "@/lib/useApi";
import { disablePush, enablePush, pushState, type PushState } from "@/lib/push";
import { Button, Card, ErrorNote, Field } from "@/components/ui";
import { RequireAuth } from "@/components/RequireAuth";

type Prefs = Schemas["PrefsOut"];
type Consents = Schemas["ConsentsOut"];

const TIERS = [
  ["stop_safely", "Only “Stop safely”"],
  ["service_soon", "“Service soon” and worse"],
  ["watch", "Also “Keep an eye on it”"],
] as const;

const select = "w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5";

function PushToggle() {
  const [state, setState] = useState<PushState | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    pushState().then(setState, () => setState("unsupported"));
  }, []);
  async function toggle() {
    setBusy(true);
    setError("");
    try {
      setState(state === "on" ? await disablePush() : await enablePush());
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between gap-3">
        <div>
          <p className="font-medium">Push notifications on this device</p>
          <p className="text-sm text-slate-600" data-testid="push-state">
            {state === null && "Checking…"}
            {state === "on" && "On"}
            {state === "off" && "Off"}
            {state === "denied" && "Blocked in this browser's settings. Allow notifications for this site, then come back."}
            {state === "unsupported" &&
              "This browser can't receive push. On iPhone, add AutoCare to your Home Screen first (Share → Add to Home Screen)."}
          </p>
        </div>
        {(state === "on" || state === "off") && (
          <Button onClick={toggle} disabled={busy}>
            {state === "on" ? "Turn off" : "Turn on"}
          </Button>
        )}
      </div>
      <ErrorNote>{error}</ErrorNote>
    </div>
  );
}

function Notifications() {
  const prefs = useApi<Prefs>("/me/notification-prefs");
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState("");
  const [test, setTest] = useState("");

  async function onSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    setSaved(false);
    setError("");
    try {
      await api("/me/notification-prefs", {
        method: "PATCH",
        body: {
          push: f.get("push") === "on",
          email: f.get("email") === "on",
          weekly_email: f.get("weekly_email") === "on",
          min_push_severity: String(f.get("min")),
          quiet_start: String(f.get("quiet_start")),
          quiet_end: String(f.get("quiet_end")),
        },
      });
      await prefs.reload();
      setSaved(true);
    } catch (err) {
      setError((err as Error).message);
    }
  }
  async function sendTest() {
    setTest("Sending…");
    try {
      const r = await api<{ push: string; email: string }>("/me/test-notification", { method: "POST" });
      const word = (s: string) => (s.startsWith("sent") ? "sent" : s.startsWith("skipped") ? "not set up" : "failed");
      setTest(`Push: ${word(r.push)} · Email: ${word(r.email)}`);
    } catch (err) {
      setTest((err as Error).message);
    }
  }

  const p = prefs.data;
  return (
    <Card>
      <h2 className="text-lg font-semibold">Notifications</h2>
      <p className="mt-1 rounded-lg bg-amber-50 p-3 text-sm text-amber-900">
        An urgent alert reaches a driver quickly only if they installed the app with notifications on. Email can take
        minutes and is easy to miss while driving.
      </p>
      <div className="mt-4">
        <PushToggle />
      </div>
      {p && (
        <form onSubmit={onSubmit} className="mt-4 space-y-3 border-t border-slate-100 pt-4" aria-label="Notification settings">
          <label className="flex items-center gap-2">
            <input type="checkbox" name="push" defaultChecked={p.push} /> Send push notifications
          </label>
          <label className="block">
            <span className="mb-1 block text-sm font-medium">Push me for</span>
            <select name="min" defaultValue={p.min_push_severity} className={select}>
              {TIERS.map(([v, l]) => (
                <option key={v} value={v}>
                  {l}
                </option>
              ))}
            </select>
          </label>
          <div className="grid grid-cols-2 gap-3">
            <Field label="Quiet from" name="quiet_start" type="time" defaultValue={p.quiet_start.slice(0, 5)} required />
            <Field label="Until" name="quiet_end" type="time" defaultValue={p.quiet_end.slice(0, 5)} required />
          </div>
          <p className="text-xs text-slate-500">“Stop safely” always comes through, even in quiet hours.</p>
          <label className="flex items-center gap-2">
            <input type="checkbox" name="email" defaultChecked={p.email} /> Email me alerts too
          </label>
          <label className="flex items-center gap-2">
            <input type="checkbox" name="weekly_email" defaultChecked={p.weekly_email} /> Weekly report by email
          </label>
          <ErrorNote>{error}</ErrorNote>
          <div className="flex items-center gap-3">
            <Button type="submit">Save</Button>
            {saved && <span className="text-sm text-green-700">Saved</span>}
          </div>
        </form>
      )}
      <div className="mt-4 border-t border-slate-100 pt-4">
        <button onClick={sendTest} className="text-sm font-medium text-teal-800 underline">
          Send me a test
        </button>
        {test && (
          <p className="mt-1 text-sm text-slate-600" data-testid="test-result">
            {test}
          </p>
        )}
      </div>
    </Card>
  );
}

function ConsentsCard() {
  const c = useApi<Consents>("/me/consents");
  const [error, setError] = useState("");
  async function toggle(purpose: string, active: boolean) {
    setError("");
    try {
      await api(`/me/consents/${purpose}`, { method: active ? "DELETE" : "POST" });
      void c.reload();
    } catch (err) {
      setError((err as Error).message);
    }
  }
  return (
    <Card>
      <h2 className="text-lg font-semibold">What you&apos;ve agreed to</h2>
      <ul className="mt-2 space-y-3">
        {c.data?.purposes.map((p) => (
          <li key={p.purpose} data-testid={`consent-${p.purpose}`}>
            <div className="flex items-start justify-between gap-3">
              <div>
                <p className="font-medium">{p.title}</p>
                <p className="text-sm text-slate-600">{p.text}</p>
                {p.needs_reconsent && <p className="text-sm text-amber-800">The wording changed since you agreed. Please review.</p>}
              </div>
              {p.required ? (
                <span className="whitespace-nowrap text-xs text-slate-500">Required</span>
              ) : (
                <button onClick={() => toggle(p.purpose, p.active)} className="whitespace-nowrap text-sm font-medium text-teal-800 underline">
                  {p.active ? "Withdraw" : "Agree"}
                </button>
              )}
            </div>
          </li>
        ))}
      </ul>
      <ErrorNote>{error}</ErrorNote>
    </Card>
  );
}

function MyData() {
  const router = useRouter();
  const [confirmText, setConfirmText] = useState("");
  const [error, setError] = useState("");
  async function download() {
    setError("");
    try {
      const data = await api<unknown>("/me/export");
      const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }));
      const a = Object.assign(document.createElement("a"), { href: url, download: "autocare-my-data.json" });
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      setError((err as Error).message);
    }
  }
  async function del(e: FormEvent) {
    e.preventDefault();
    setError("");
    try {
      await api("/me", { method: "DELETE" });
      await logout().catch(() => {});
      router.replace("/");
    } catch (err) {
      setError((err as Error).message);
    }
  }
  return (
    <Card>
      <h2 className="text-lg font-semibold">Your data</h2>
      <button onClick={download} className="mt-2 text-sm font-medium text-teal-800 underline">
        Download everything AutoCare holds about you
      </button>
      <form onSubmit={del} className="mt-4 space-y-2 border-t border-slate-100 pt-4" aria-label="Delete account">
        <p className="font-medium text-red-800">Delete my account</p>
        <p className="text-sm text-slate-600">
          You&apos;re signed out at once. Cars you own are removed for everyone you shared them with. This can&apos;t be undone.
        </p>
        <Field label='Type "DELETE" to confirm' name="confirm" value={confirmText} onChange={(e) => setConfirmText(e.target.value)} autoComplete="off" />
        <button type="submit" disabled={confirmText !== "DELETE"} className="rounded-lg bg-red-700 px-4 py-2.5 font-medium text-white disabled:opacity-40">
          Delete my account
        </button>
      </form>
      <ErrorNote>{error}</ErrorNote>
    </Card>
  );
}

export default function SettingsPage() {
  return (
    <RequireAuth>
      <div className="space-y-4">
        <Link href="/garage" className="text-sm text-slate-600 underline">
          ← Garage
        </Link>
        <h1 className="text-2xl font-semibold">Settings</h1>
        <Notifications />
        <ConsentsCard />
        <MyData />
      </div>
    </RequireAuth>
  );
}
