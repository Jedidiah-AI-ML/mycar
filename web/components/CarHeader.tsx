"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { carName, useCar } from "@/lib/car";
import { ErrorNote } from "./ui";

const TABS = [
  ["", "Overview"],
  ["/alerts", "Alerts"],
  ["/maintenance", "Maintenance"],
  ["/codes", "Fault codes"],
  ["/health", "Health"],
  ["/reports", "Reports"],
  ["/sharing", "Sharing"],
  ["/device", "Device"],
] as const;

export function CarHeader() {
  const { id, data: car, error } = useCar();
  const path = usePathname();
  const base = `/cars/${id}`;
  return (
    <div className="mb-5">
      <Link href="/garage" className="text-sm text-slate-600 underline">
        ← Garage
      </Link>
      <h1 className="mt-1 text-2xl font-semibold">{car ? carName(car) : "…"}</h1>
      {car && (
        <p className="text-sm text-slate-600">
          {car.make} {car.model} {car.year}
          {car.my_role !== "owner" && <> · you&apos;re a {car.my_role}</>}
        </p>
      )}
      <ErrorNote>{error?.status === 404 ? "This car doesn't exist or isn't shared with you." : error?.detail}</ErrorNote>
      <nav className="-mx-4 mt-3 flex gap-1 overflow-x-auto border-b border-slate-200 px-4" aria-label="Car sections">
        {TABS.map(([sub, label]) => {
          const href = base + sub;
          const on = sub === "" ? path === href : path.startsWith(href);
          return (
            <Link
              key={sub}
              href={href}
              aria-current={on ? "page" : undefined}
              className={`whitespace-nowrap border-b-2 px-3 py-2 text-sm font-medium ${
                on ? "border-teal-700 text-teal-800" : "border-transparent text-slate-600 hover:text-slate-900"
              }`}
            >
              {label}
            </Link>
          );
        })}
      </nav>
    </div>
  );
}
