const LAGOS = "Africa/Lagos";

export function km(n: number | null | undefined): string {
  return n == null ? "—" : `${Math.round(n).toLocaleString("en-GB")} km`;
}

export function date(iso: string | null | undefined): string {
  if (!iso) return "—";
  return new Date(iso.length === 10 ? `${iso}T12:00:00Z` : iso).toLocaleDateString("en-GB", {
    day: "numeric",
    month: "short",
    year: "numeric",
    timeZone: LAGOS,
  });
}

export function time(iso: string | null | undefined): string {
  if (!iso) return "—";
  return new Date(iso).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", timeZone: LAGOS });
}

export function ago(iso: string | null | undefined, now = Date.now()): string {
  if (!iso) return "never";
  const s = Math.max(0, Math.round((now - new Date(iso).getTime()) / 1000));
  if (s < 60) return "just now";
  const m = Math.round(s / 60);
  if (m < 60) return `${m} min ago`;
  const h = Math.round(m / 60);
  if (h < 48) return `${h} h ago`;
  return `${Math.round(h / 24)} days ago`;
}

export function bytes(n: number): string {
  if (n < 1024) return `${n} B`;
  if (n < 1024 ** 2) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / 1024 ** 2).toFixed(1)} MB`;
}

export function duration(s: number | null | undefined): string {
  if (s == null) return "—";
  const m = Math.round(s / 60);
  return m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${m % 60} min`;
}

/** Tailwind classes for the four urgency levels used across the app. */
export const tone = {
  ok: "bg-emerald-50 text-emerald-800 border-emerald-200",
  watch: "bg-amber-50 text-amber-900 border-amber-200",
  bad: "bg-red-50 text-red-800 border-red-200",
  unknown: "bg-slate-50 text-slate-600 border-slate-200",
} as const;
export type Tone = keyof typeof tone;

export const TIER: Record<string, { label: string; tone: Tone }> = {
  stop_safely: { label: "Stop safely", tone: "bad" },
  service_soon: { label: "Service soon", tone: "bad" },
  watch: { label: "Keep an eye on it", tone: "watch" },
  info: { label: "Worth knowing", tone: "unknown" },
};

/** The tier words the API writes into stored reports (services/alerts/score.py TIER_WORDS). */
export const WORD_TONE: Record<string, Tone> = { "Stop safely": "bad", "Service soon": "bad", Watch: "watch", Info: "unknown" };

/** API units to what people expect to read. */
export const unit = (u: string | null | undefined) => ({ degC: "°C", kmh: "km/h", pct: "%" })[u ?? ""] ?? u ?? "";
