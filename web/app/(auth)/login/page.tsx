"use client";

import { useState, type FormEvent } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { nextFromUrl, useNextQuery } from "@/lib/next";
import { ApiError, login } from "@/lib/api";
import { Button, Card, ErrorNote, Field } from "@/components/ui";
import { RedirectIf } from "@/components/RedirectIf";

export default function LoginPage() {
  const router = useRouter();
  const nextQuery = useNextQuery();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function onSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    setBusy(true);
    setError("");
    try {
      await login(String(f.get("email")), String(f.get("password")));
      router.replace(nextFromUrl());
    } catch (err) {
      setError(err instanceof ApiError && err.status === 401 ? "That email and password don't match." : (err as Error).message);
      setBusy(false);
    }
  }

  return (
    <Card className="mx-auto max-w-md">
      <RedirectIf signedIn to={nextFromUrl} />
      <h1 className="mb-4 text-2xl font-semibold">Log in</h1>
      <form onSubmit={onSubmit} className="space-y-4">
        <Field label="Email" name="email" type="email" autoComplete="email" required />
        <Field label="Password" name="password" type="password" autoComplete="current-password" required />
        <ErrorNote>{error}</ErrorNote>
        <Button type="submit" disabled={busy} className="w-full">
          {busy ? "Logging in…" : "Log in"}
        </Button>
      </form>
      <p className="mt-4 text-sm text-slate-600">
        New here?{" "}
        <Link href={"/signup" + nextQuery} className="font-medium text-teal-800 underline">
          Create an account
        </Link>
      </p>
    </Card>
  );
}
