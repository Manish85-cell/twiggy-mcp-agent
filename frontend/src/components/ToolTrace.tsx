import { ChevronRight, LoaderCircle, Wrench } from "lucide-react";
import type { Any } from "@/lib/api";

export interface Trace {
  tool: string;
  args: Any;
  ok?: boolean;
  ms?: number;
  summary?: string;
  code?: string;
}

export default function ToolTrace({ t }: { t: Trace }) {
  return (
    <details className="group mb-1.5 rounded-lg border border-slate-800 bg-slate-900/60 text-xs">
      <summary className="flex cursor-pointer list-none items-center gap-2 px-3 py-2">
        <ChevronRight size={13} className="shrink-0 text-slate-500 transition group-open:rotate-90" />
        <Wrench size={13} className="shrink-0 text-slate-500" />
        <span className="truncate font-mono text-slate-200">{t.tool}</span>
        <span className="ml-auto text-slate-500">{t.ms !== undefined && `${Math.round(t.ms)} ms`}</span>
        {t.ok === undefined ? (
          <LoaderCircle size={13} className="animate-spin text-orange-400" />
        ) : (
          <span
            className={`rounded px-1.5 py-0.5 font-semibold ${
              t.ok ? "bg-emerald-500/15 text-emerald-300" : "bg-rose-500/15 text-rose-300"
            }`}
          >
            {t.ok ? "OK" : `BLOCKED: ${t.code ?? "ERROR"}`}
          </span>
        )}
      </summary>
      <div className="border-t border-slate-800 px-3 py-2">
        <pre className="overflow-x-auto text-slate-400">{JSON.stringify(t.args, null, 2)}</pre>
        {t.summary && <p className="mt-1 text-slate-300">{t.summary}</p>}
      </div>
    </details>
  );
}
