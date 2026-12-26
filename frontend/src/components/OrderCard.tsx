"use client";

import { Check, Clock, MapPin } from "lucide-react";
import { Order, rupees } from "@/lib/api";

const STAGES = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"];
const pretty = (status: string) => status.replace(/_/g, " ").toLowerCase();
export const isActive = (status: string) => status !== "DELIVERED" && status !== "CANCELLED";

export default function OrderCard({
  order,
  onCancel,
  busy,
}: {
  order: Order;
  onCancel: (id: string) => void;
  busy: boolean;
}) {
  const reached = STAGES.indexOf(order.status);
  const cancelled = order.status === "CANCELLED";
  return (
    <section className="rounded-xl border border-slate-800 bg-slate-900/80 p-3 text-sm">
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <p className="truncate font-semibold">{order.restaurant.name}</p>
          <p className="font-mono text-xs text-slate-500">{order.id}</p>
        </div>
        <span
          className={`shrink-0 rounded-full px-2 py-0.5 text-xs font-semibold capitalize ${
            cancelled ? "bg-rose-500/15 text-rose-300" : "bg-orange-500/15 text-orange-300"
          }`}
        >
          {pretty(order.status)}
        </span>
      </div>

      {!cancelled && (
        <ol className="my-3 grid grid-cols-5 gap-1" aria-label="Order progress">
          {STAGES.map((stage, i) => (
            <li key={stage} aria-current={i === reached ? "step" : undefined}>
              <div className={`h-1.5 rounded-full ${i <= reached ? "bg-[#FF5722]" : "bg-slate-700"}`} />
              <p className={`mt-1 text-center text-[9px] leading-tight capitalize ${i <= reached ? "text-slate-200" : "text-slate-500"}`}>
                {i < reached && <Check size={9} className="mx-auto text-emerald-400" />}
                {pretty(stage)}
              </p>
            </li>
          ))}
        </ol>
      )}

      {isActive(order.status) && (
        <p className="flex items-center gap-1 text-xs text-slate-300">
          <Clock size={12} /> ETA about {order.eta_minutes} min
        </p>
      )}
      <p className="mt-1 flex items-start gap-1 text-xs text-slate-400">
        <MapPin size={12} className="mt-0.5 shrink-0" /> {order.delivery_address}
      </p>
      <ul className="mt-2 text-xs text-slate-300">
        {order.items.map((item, i) => (
          <li key={`${item.dish_id}-${i}`}>
            {item.quantity} × {item.name}
            {item.added_by && <span className="text-slate-500"> ({item.added_by})</span>}
          </li>
        ))}
      </ul>
      <div className="mt-2 flex items-center justify-between">
        <strong>{rupees(order.total_amount)}</strong>
        {(order.status === "PLACED" || order.status === "ACCEPTED") && (
          <button
            disabled={busy}
            onClick={() => onCancel(order.id)}
            className="rounded-lg border border-rose-500/50 px-2.5 py-1 text-xs text-rose-300 hover:bg-rose-500/10 disabled:opacity-50"
          >
            Cancel Order
          </button>
        )}
      </div>
    </section>
  );
}
