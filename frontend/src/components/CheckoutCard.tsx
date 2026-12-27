"use client";

import { AlertTriangle, Clock, MapPin } from "lucide-react";
import { useState } from "react";
import { CheckoutPreview, rupees } from "@/lib/api";
import { ghostButton, primaryButton } from "./ui";

export default function CheckoutCard({
  preview,
  busy,
  onConfirm,
  onCancel,
}: {
  preview: CheckoutPreview;
  busy: boolean;
  onConfirm: (confirmHighValue: boolean) => void;
  onCancel: () => void;
}) {
  const [agreed, setAgreed] = useState(false);
  const highValue = preview.requires_high_value_reconfirmation;
  const rows: [string, number][] = [
    ["Subtotal", preview.subtotal],
    ["Delivery fee", preview.delivery_fee],
    ["Taxes", preview.taxes],
  ];

  return (
    <section aria-label="Checkout preview" className="rounded-xl border border-[#FF5722]/70 bg-orange-500/5 p-3 text-sm">
      <h3 className="font-semibold">Checkout · {preview.restaurant?.name}</h3>
      <ul className="my-2 space-y-1">
        {preview.items.map((i) => (
          <li key={`${i.dish_id}-${i.added_by ?? ""}`} className="flex justify-between gap-2">
            <span>
              {i.quantity} × {i.name}
              {i.added_by && <span className="text-slate-500"> ({i.added_by})</span>}
            </span>
            <span className="shrink-0">{rupees(i.line_total)}</span>
          </li>
        ))}
      </ul>
      <dl className="border-t border-slate-800 pt-2 text-xs text-slate-400">
        {rows.map(([label, value]) => (
          <div key={label} className="flex justify-between">
            <dt>{label}</dt>
            <dd>{rupees(value)}</dd>
          </div>
        ))}
        <div className="mt-1 flex justify-between text-sm font-semibold text-slate-100">
          <dt>Total</dt>
          <dd>{rupees(preview.total_amount)}</dd>
        </div>
      </dl>
      <p className="mt-2 flex items-center gap-1 text-xs text-slate-300">
        <Clock size={12} /> About {preview.eta_minutes} min
      </p>
      <p className="mt-1 flex items-start gap-1 text-xs text-slate-400">
        <MapPin size={12} className="mt-0.5 shrink-0" /> {preview.delivery_address}
      </p>

      {preview.exceeds_budget && (
        <p role="alert" className="mt-2 rounded-lg bg-amber-500/10 p-2 text-xs text-amber-200">
          {rupees(preview.total_amount - preview.default_budget)} over your {rupees(preview.default_budget)} budget.
        </p>
      )}
      {highValue && (
        <div className="mt-2 rounded-lg border border-rose-500/50 bg-rose-500/10 p-2 text-xs text-rose-100">
          <p className="flex gap-2">
            <AlertTriangle size={15} className="shrink-0" /> High-value order above ₹2,000.
          </p>
          <label className="mt-2 flex cursor-pointer items-start gap-2">
            <input type="checkbox" className="mt-0.5 accent-[#FF5722]" checked={agreed}
              onChange={(e) => setAgreed(e.target.checked)} />
            I re-confirm placing this order above ₹2,000
          </label>
        </div>
      )}

      <button
        disabled={busy || (highValue && !agreed)}
        onClick={() => onConfirm(highValue && agreed)}
        className={`${primaryButton} mt-3 w-full`}
      >
        Confirm &amp; Place Order
      </button>
      <button disabled={busy} onClick={onCancel} className={`${ghostButton} mt-2 w-full`}>
        Cancel Preview
      </button>
      <p className="mt-2 text-center text-[11px] text-slate-500">This preview is valid for 5 minutes.</p>
    </section>
  );
}
