"use client";

import { useState, type FormEvent } from "react";
import { useRouter } from "next/navigation";
import { api, type Schemas } from "@/lib/api";
import { useCar } from "@/lib/car";
import { invalidate, useApi } from "@/lib/useApi";
import { date } from "@/lib/format";
import { Button, Card, ErrorNote } from "@/components/ui";
import { Badge } from "@/components/Badge";

type Access = Schemas["AccessOut"];
type Invite = Schemas["InviteOut"];
type Me = Schemas["UserOut"];

const ROLE: Record<string, string> = {
  owner: "Owner",
  manager: "Manager: can log services, run scans, claim the device",
  viewer: "Viewer: can see everything, change nothing",
};

const select = "rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-sm";

function Invites({ id }: { id: string }) {
  const list = useApi<Invite[]>(`/vehicles/${id}/invites`);
  const [made, setMade] = useState<Invite | null>(null);
  const [error, setError] = useState("");
  const [copied, setCopied] = useState(false);

  async function onSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setError("");
    setCopied(false);
    try {
      const role = String(new FormData(e.currentTarget).get("role"));
      setMade(await api<Invite>(`/vehicles/${id}/invites`, { method: "POST", body: { role } }));
      void list.reload();
    } catch (err) {
      setError((err as Error).message);
    }
  }
  async function cancel(inv: Invite) {
    await api(`/vehicles/${id}/invites/${inv.id}`, { method: "DELETE" }).catch((e) => setError(e.message));
    if (made?.id === inv.id) setMade(null);
    void list.reload();
  }
  const link = made?.path ? `${location.origin}${made.path}` : "";

  return (
    <Card>
      <h2 className="text-lg font-semibold">Invite someone</h2>
      <p className="text-sm text-slate-600">Make a link and send it however you like. It works once and expires in 7 days.</p>
      <form onSubmit={onSubmit} className="mt-3 flex flex-wrap items-center gap-2">
        <label className="text-sm">
          As a{" "}
          <select name="role" className={select} defaultValue="viewer" aria-label="Invite role">
            <option value="viewer">viewer</option>
            <option value="manager">manager</option>
          </select>
        </label>
        <Button type="submit">Make invite link</Button>
      </form>
      {link && (
        <div className="mt-3 rounded-lg bg-slate-50 p-3">
          <p className="break-all font-mono text-sm" data-testid="invite-link">
            {link}
          </p>
          <div className="mt-2 flex gap-3 text-sm">
            <button
              onClick={() => navigator.clipboard.writeText(link).then(() => setCopied(true), () => {})}
              className="font-medium text-teal-800 underline"
            >
              {copied ? "Copied" : "Copy"}
            </button>
            {"share" in navigator && (
              <button onClick={() => navigator.share({ title: "AutoCare invite", url: link }).catch(() => {})} className="font-medium text-teal-800 underline">
                Share…
              </button>
            )}
          </div>
          <p className="mt-1 text-xs text-slate-500">This link is shown only now. Make a new one if you lose it.</p>
        </div>
      )}
      <ErrorNote>{error}</ErrorNote>
      {!!list.data?.length && (
        <ul className="mt-3 divide-y divide-slate-100 text-sm" aria-label="Open invites">
          {list.data.map((inv) => (
            <li key={inv.id} className="flex items-center justify-between py-2">
              <span>
                {inv.role} invite · expires {date(inv.expires_at)}
              </span>
              <button onClick={() => cancel(inv)} className="text-red-700 underline">
                Cancel
              </button>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

export default function SharingPage() {
  const router = useRouter();
  const { id, data: car, canManage } = useCar();
  const me = useApi<Me>("/me");
  const people = useApi<Access[]>(canManage ? `/vehicles/${id}/access` : null);
  const [error, setError] = useState("");
  const isOwner = car?.my_role === "owner";

  async function change(a: Access, role: string) {
    setError("");
    try {
      await api(`/vehicles/${id}/access/${a.user_id}`, { method: "PATCH", body: { role } });
      void people.reload();
    } catch (err) {
      setError((err as Error).message);
    }
  }
  async function remove(userId: string, leaving: boolean) {
    if (!confirm(leaving ? "Leave this car? You'll need a new invite to see it again." : "Remove this person's access?")) return;
    setError("");
    try {
      await api(`/vehicles/${id}/access/${userId}`, { method: "DELETE" });
      if (leaving) {
        invalidate("/fleet");
        router.replace("/garage");
      } else void people.reload();
    } catch (err) {
      setError((err as Error).message);
    }
  }

  if (!car) return <p className="text-slate-500">Loading…</p>;
  return (
    <div className="space-y-4">
      {canManage ? (
        <Card>
          <h2 className="text-lg font-semibold">Who has access</h2>
          <ul className="mt-1 divide-y divide-slate-100" aria-label="People with access">
            {people.data?.map((a) => (
              <li key={a.user_id} className="flex flex-wrap items-center justify-between gap-2 py-3" data-testid={`person-${a.email}`}>
                <div>
                  <p className="font-medium">
                    {a.display_name}
                    {a.user_id === me.data?.id && " (you)"}
                  </p>
                  <p className="text-xs text-slate-500">{a.email}</p>
                </div>
                {isOwner && a.role !== "owner" ? (
                  <div className="flex items-center gap-3">
                    <select className={select} value={a.role} onChange={(e) => change(a, e.target.value)} aria-label={`Role for ${a.display_name}`}>
                      <option value="viewer">Viewer</option>
                      <option value="manager">Manager</option>
                    </select>
                    <button onClick={() => remove(a.user_id, false)} className="text-sm text-red-700 underline">
                      Remove
                    </button>
                  </div>
                ) : (
                  <Badge t={a.role === "owner" ? "ok" : "unknown"}>{a.role}</Badge>
                )}
              </li>
            ))}
          </ul>
          <ul className="mt-3 space-y-0.5 text-xs text-slate-500">
            {Object.entries(ROLE).map(([k, v]) => (
              <li key={k}>{v}</li>
            ))}
          </ul>
        </Card>
      ) : (
        <Card>
          <p>You&apos;re a viewer on this car: you can see everything but change nothing.</p>
        </Card>
      )}
      {isOwner && <Invites id={id} />}
      <ErrorNote>{error}</ErrorNote>
      {!isOwner && me.data && (
        <button onClick={() => remove(me.data!.id, true)} className="text-sm font-medium text-red-700 underline">
          Leave this car
        </button>
      )}
    </div>
  );
}
