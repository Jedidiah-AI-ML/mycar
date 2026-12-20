"use client";

import { Suspense, useEffect, useState } from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { api, ApiError, type Schemas } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { invalidate } from "@/lib/useApi";
import { date } from "@/lib/format";
import { Button, Card, ErrorNote } from "@/components/ui";

type Preview = Schemas["InvitePreview"];

const GONE: Record<string, string> = {
  used: "This invite has already been used.",
  expired: "This invite has expired. Ask for a new one.",
  cancelled: "This invite was cancelled.",
};

/** Q5: an invite link opens here. Anyone can see what it's for; accepting needs an account. */
function Invite() {
  const token = String(useParams<{ token: string }>().token);
  const router = useRouter();
  const { ready, signedIn } = useAuth();
  const [preview, setPreview] = useState<Preview | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  // The preview needs no login, so it's fetched directly (useApi waits for one).
  useEffect(() => {
    let live = true;
    api<Preview>(`/invites/${token}`, { auth: false }).then(
      (p) => live && setPreview(p),
      (e: ApiError) => live && setError(e.status === 404 ? "This invite link isn't valid." : e.message),
    );
    return () => {
      live = false;
    };
  }, [token]);
  const here = `/invite/${token}`;

  async function accept() {
    setBusy(true);
    setError("");
    try {
      const r = await api<{ vehicle_id: string }>(`/invites/${token}/accept`, { method: "POST" });
      invalidate("/fleet");
      router.replace(`/cars/${r.vehicle_id}`);
    } catch (err) {
      setError((err as Error).message);
      setBusy(false);
    }
  }

  return (
    <Card className="mx-auto max-w-md">
      <h1 className="text-2xl font-semibold">You&apos;re invited</h1>
      <ErrorNote>{error}</ErrorNote>
      {preview && (
        <>
          <p className="mt-2">
            {preview.invited_by ?? "Someone"} invited you to see <span className="font-semibold">{preview.car}</span> on AutoCare as a{" "}
            <span className="font-semibold">{preview.role}</span>.
          </p>
          {preview.state !== "valid" ? (
            <p className="mt-3 text-slate-700">{GONE[preview.state]}</p>
          ) : !ready ? null : signedIn ? (
            <Button onClick={accept} disabled={busy} className="mt-4 w-full">
              {busy ? "Joining…" : "Accept invite"}
            </Button>
          ) : (
            <div className="mt-4 space-y-2">
              <Link href={`/signup?next=${encodeURIComponent(here)}`} className="block">
                <Button className="w-full">Create an account to accept</Button>
              </Link>
              <p className="text-center text-sm">
                Already have one?{" "}
                <Link href={`/login?next=${encodeURIComponent(here)}`} className="font-medium text-teal-800 underline">
                  Log in
                </Link>
              </p>
            </div>
          )}
          {preview.state === "valid" && <p className="mt-3 text-xs text-slate-500">Expires {date(preview.expires_at)}.</p>}
        </>
      )}
    </Card>
  );
}

export default function InvitePage() {
  return (
    <Suspense fallback={<p className="text-slate-500">Loading…</p>}>
      <Invite />
    </Suspense>
  );
}
