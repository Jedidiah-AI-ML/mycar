"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { api, logout, type Schemas } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { Button, Card, ErrorNote } from "@/components/ui";
import { RedirectIf } from "@/components/RedirectIf";

type Car = Schemas["VehicleWithRole"];
type Me = Schemas["UserOut"];

export default function GaragePage() {
  const { ready, signedIn } = useAuth();
  const router = useRouter();
  const [me, setMe] = useState<Me | null>(null);
  const [cars, setCars] = useState<Car[] | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!ready || !signedIn) return;
    Promise.all([api<Me>("/me"), api<Car[]>("/vehicles")])
      .then(([m, c]) => {
        setMe(m);
        setCars(c);
      })
      .catch((e: Error) => setError(e.message));
  }, [ready, signedIn]);

  async function onLogout() {
    await logout().catch(() => {});
    router.replace("/login");
  }

  return (
    <div className="space-y-5">
      <RedirectIf signedIn={false} to="/login" />
      <div className="flex items-center justify-between gap-3">
        <h1 className="text-2xl font-semibold">{me ? `${me.display_name}'s garage` : "Your garage"}</h1>
        <button onClick={onLogout} className="text-sm font-medium text-slate-600 underline hover:text-slate-900">
          Log out
        </button>
      </div>
      <ErrorNote>{error}</ErrorNote>
      {cars === null && !error && <p className="text-slate-500">Loading…</p>}
      {cars?.length === 0 && (
        <Card className="text-center">
          <h2 className="text-lg font-semibold">No cars yet</h2>
          <p className="mt-1 text-slate-600">Add your car, then claim the device plugged into it.</p>
          <Link href="/cars/new">
            <Button className="mt-4">Add a car</Button>
          </Link>
        </Card>
      )}
      {cars && cars.length > 0 && (
        <ul className="space-y-3">
          {cars.map((c) => (
            <li key={c.id}>
              <Card>
                <p className="font-medium">{c.nickname || `${c.make} ${c.model}`}</p>
                <p className="text-sm text-slate-600">
                  {c.year} · {c.my_role}
                </p>
              </Card>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
