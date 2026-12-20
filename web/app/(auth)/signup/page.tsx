"use client";

import { useEffect, useState, type FormEvent } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { nextFromUrl, useNextQuery } from "@/lib/next";
import { api, ApiError, login, type Schemas } from "@/lib/api";
import { Button, Card, ErrorNote, Field } from "@/components/ui";
import { RedirectIf } from "@/components/RedirectIf";

type Texts = Schemas["ConsentTextsOut"];
type Purpose = Schemas["ConsentPurpose"];

/**
 * Consent first (PRD 10, NDPA): the three purposes are shown before any personal data is
 * asked for, each with its own checkbox, none pre-ticked. Only the required one blocks.
 */
export default function SignupPage() {
  const router = useRouter();
  const nextQuery = useNextQuery();
  const [texts, setTexts] = useState<Texts | null>(null);
  const [agreed, setAgreed] = useState<Set<Purpose>>(new Set());
  const [step, setStep] = useState<"consent" | "details">("consent");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api<Texts>("/consent-texts", { auth: false })
      .then(setTexts)
      .catch((e: Error) => setError(e.message));
  }, []);

  const missing = texts?.purposes.filter((p) => p.required && !agreed.has(p.purpose)) ?? [];
  const toggle = (p: Purpose) =>
    setAgreed((s) => {
      const n = new Set(s);
      if (n.has(p)) n.delete(p);
      else n.add(p);
      return n;
    });

  async function onSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    const email = String(f.get("email"));
    const password = String(f.get("password"));
    setBusy(true);
    setError("");
    try {
      await api("/auth/register", {
        method: "POST",
        auth: false,
        body: { email, password, display_name: String(f.get("name")), consents: [...agreed] },
      });
      await login(email, password);
      router.replace(nextFromUrl());
    } catch (err) {
      setError(
        err instanceof ApiError && err.status === 409
          ? "An account with this email already exists. Log in instead."
          : (err as Error).message,
      );
      setBusy(false);
    }
  }

  return (
    <Card className="mx-auto max-w-lg">
      <RedirectIf signedIn to={nextFromUrl} />
      <p className="text-sm text-slate-500">Step {step === "consent" ? 1 : 2} of 2</p>
      {step === "consent" ? (
        <>
          <h1 className="mb-1 text-2xl font-semibold">Before we start</h1>
          <p className="mb-4 text-slate-600">Choose what AutoCare may do with your car&apos;s data. You can change this later in your account.</p>
          {!texts && !error && <p className="text-slate-500">Loading…</p>}
          <div className="space-y-3">
            {texts?.purposes.map((p) => (
              <label key={p.purpose} className="flex gap-3 rounded-lg border border-slate-200 p-3 hover:bg-slate-50">
                <input
                  type="checkbox"
                  className="mt-1 size-5 shrink-0 accent-teal-700"
                  checked={agreed.has(p.purpose)}
                  onChange={() => toggle(p.purpose)}
                  name={p.purpose}
                />
                <span>
                  <span className="font-medium">{p.title}</span>{" "}
                  <span className={`text-xs font-medium ${p.required ? "text-red-700" : "text-slate-500"}`}>
                    {p.required ? "Required" : "Optional"}
                  </span>
                  <span className="mt-1 block text-sm text-slate-600">{p.text}</span>
                </span>
              </label>
            ))}
          </div>
          <ErrorNote>{error}</ErrorNote>
          <Button className="mt-4 w-full" disabled={!texts || missing.length > 0} onClick={() => setStep("details")}>
            Continue
          </Button>
          {texts && missing.length > 0 && (
            <p className="mt-2 text-center text-xs text-slate-500">The required item is needed to run AutoCare at all.</p>
          )}
        </>
      ) : (
        <>
          <h1 className="mb-4 text-2xl font-semibold">Create your account</h1>
          <form onSubmit={onSubmit} className="space-y-4">
            <Field label="Your name" name="name" autoComplete="name" required maxLength={100} />
            <Field label="Email" name="email" type="email" autoComplete="email" required />
            <Field
              label="Password"
              name="password"
              type="password"
              autoComplete="new-password"
              required
              minLength={10}
              maxLength={128}
              hint="At least 10 characters."
            />
            <ErrorNote>{error}</ErrorNote>
            <div className="flex gap-3">
              <button type="button" className="rounded-lg border border-slate-300 px-4 py-2.5" onClick={() => setStep("consent")}>
                Back
              </button>
              <Button type="submit" disabled={busy} className="flex-1">
                {busy ? "Creating…" : "Create account"}
              </Button>
            </div>
          </form>
        </>
      )}
      <p className="mt-4 text-sm text-slate-600">
        Already have an account?{" "}
        <Link href={"/login" + nextQuery} className="font-medium text-teal-800 underline">
          Log in
        </Link>
      </p>
    </Card>
  );
}
