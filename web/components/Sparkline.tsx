/** Hand-written SVG sparkline (no chart library, Q1): the values, plus this car's usual band. */
export function Sparkline({
  values,
  typical,
  spread,
  width = 160,
  height = 40,
  label,
}: {
  values: number[];
  typical?: number | null;
  spread?: number | null;
  width?: number;
  height?: number;
  label: string;
}) {
  if (values.length < 2) return <span className="text-xs text-slate-400">Not enough trips yet</span>;
  const band = typical != null && spread != null ? [typical - 2 * spread, typical + 2 * spread] : null;
  const lo = Math.min(...values, ...(band ?? []));
  const hi = Math.max(...values, ...(band ?? []));
  const span = hi - lo || 1;
  const x = (i: number) => (i / (values.length - 1)) * (width - 4) + 2;
  const y = (v: number) => height - 2 - ((v - lo) / span) * (height - 4);
  const pts = values.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(" ");
  return (
    <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} role="img" aria-label={label} className="overflow-visible">
      {band && (
        <rect x={0} width={width} y={y(band[1])} height={Math.max(1, y(band[0]) - y(band[1]))} className="fill-emerald-100" />
      )}
      <polyline points={pts} fill="none" strokeWidth={1.75} strokeLinejoin="round" className="stroke-teal-700" />
      <circle cx={x(values.length - 1)} cy={y(values[values.length - 1])} r={2.5} className="fill-teal-800" />
    </svg>
  );
}
