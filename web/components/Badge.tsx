import type { ReactNode } from "react";
import { tone, type Tone } from "@/lib/format";

export function Badge({ t, children }: { t: Tone; children: ReactNode }) {
  return <span className={`inline-block rounded-full border px-2 py-0.5 text-xs font-medium ${tone[t]}`}>{children}</span>;
}
