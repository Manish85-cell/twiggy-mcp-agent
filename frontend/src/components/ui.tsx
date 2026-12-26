"use client";

import { Check, Copy, X } from "lucide-react";
import { ReactNode, useEffect, useState } from "react";

export const inputClass =
  "w-full rounded-lg border border-slate-700 bg-slate-950/70 px-3 py-2 text-sm text-slate-100 placeholder:text-slate-500 focus:border-orange-500 focus:outline-none";
export const primaryButton =
  "inline-flex items-center justify-center gap-2 rounded-lg bg-[#FF5722] px-4 py-2 text-sm font-semibold text-white transition hover:bg-[#ff6a3c] disabled:cursor-not-allowed disabled:opacity-50";
export const ghostButton =
  "inline-flex items-center justify-center gap-1.5 rounded-lg border border-slate-700 px-3 py-1.5 text-sm text-slate-200 transition hover:border-orange-500/60 hover:bg-slate-800 disabled:opacity-50";

/** A centred dialog, or a right-hand drawer. */
export function Dialog({
  title,
  onClose,
  children,
  drawer = false,
}: {
  title: string;
  onClose: () => void;
  children: ReactNode;
  drawer?: boolean;
}) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <div
      className={`fixed inset-0 z-50 flex bg-black/70 backdrop-blur-sm ${
        drawer ? "justify-end" : "items-center justify-center p-3"
      }`}
      onMouseDown={(e) => e.target === e.currentTarget && onClose()}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label={title}
        className={`flex flex-col overflow-hidden border-slate-800 bg-slate-900 shadow-2xl ${
          drawer ? "h-full w-full max-w-md border-l" : "max-h-full w-full max-w-xl rounded-2xl border"
        }`}
      >
        <div className="flex items-center justify-between border-b border-slate-800 px-5 py-3">
          <h2 className="font-semibold">{title}</h2>
          <button onClick={onClose} aria-label="Close" className="rounded p-1 text-slate-400 hover:text-white">
            <X size={18} />
          </button>
        </div>
        <div className="overflow-y-auto p-5">{children}</div>
      </div>
    </div>
  );
}

export function CopyButton({ text, label = "Copy" }: { text: string; label?: string }) {
  const [state, setState] = useState<"idle" | "done" | "failed">("idle");
  async function copy() {
    try {
      await navigator.clipboard.writeText(text);
      setState("done");
    } catch {
      setState("failed");
    }
    setTimeout(() => setState("idle"), 1600);
  }
  return (
    <button type="button" onClick={copy} className={ghostButton}>
      {state === "done" ? <Check size={14} className="text-emerald-400" /> : <Copy size={14} />}
      {state === "done" ? "Copied" : state === "failed" ? "Select and copy" : label}
    </button>
  );
}
