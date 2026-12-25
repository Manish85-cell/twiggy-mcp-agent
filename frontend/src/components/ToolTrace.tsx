import type { Trace } from "@/lib/api";
export default function ToolTrace({ t }: { t: Trace }) {
  const color = t.ok === undefined ? "text-slate-400" : t.ok ? "text-emerald-400" : "text-rose-400";
  const status = t.ok === undefined ? "Running" : t.ok ? "OK" : `BLOCKED: ${t.code ?? "ERROR"}`;
  return (
    <details className="mb-1 rounded border border-slate-700 px-3 py-1 text-xs">
      <summary className="cursor-pointer">{t.tool} <span className={color}>{status}</span>{t.ms !== undefined && ` ${Math.round(t.ms)} ms`}</summary>
      <pre className="overflow-x-auto py-1 text-slate-400">{JSON.stringify(t.args, null, 2)}</pre>
      {t.summary && <p>{t.summary}</p>}
    </details>
  );
}
