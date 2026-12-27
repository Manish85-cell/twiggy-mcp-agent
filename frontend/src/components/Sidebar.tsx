"use client";

import { ComponentProps } from "react";
import { RotateCcw, X } from "lucide-react";
import { Order, rupees } from "@/lib/api";
import CartPanel from "./CartPanel";
import OrderCard, { isActive } from "./OrderCard";
import { primaryButton } from "./ui";

export type Tab = "cart" | "orders";

interface Props {
  open: boolean;
  onClose: () => void;
  tab: Tab;
  setTab: (tab: Tab) => void;
  orders: Order[];
  favorite?: string;
  onCancel: (id: string) => void;
  onUsual: (restaurant: string) => void;
  cartProps: ComponentProps<typeof CartPanel>;
}

export default function Sidebar({ open, onClose, tab, setTab, orders, favorite, onCancel, onUsual, cartProps }: Props) {
  const active = orders.filter((o) => isActive(o.status));
  const past = orders.filter((o) => !isActive(o.status));
  const count = cartProps.cart?.item_count ?? 0;

  return (
    <>
      {open && <div className="fixed inset-0 z-30 bg-black/60 lg:hidden" onClick={onClose} />}
      <aside
        className={`${
          open ? "flex" : "hidden"
        } fixed inset-y-0 right-0 z-40 w-[min(22rem,100vw)] flex-col border-l border-slate-800 bg-slate-950 lg:static lg:flex lg:w-96`}
      >
        <div className="flex items-center gap-1 border-b border-slate-800 p-2" role="tablist">
          {(["cart", "orders"] as const).map((t) => (
            <button
              key={t}
              role="tab"
              aria-selected={tab === t}
              onClick={() => setTab(t)}
              className={`flex flex-1 items-center justify-center gap-2 rounded-lg py-2 text-sm font-medium capitalize ${
                tab === t ? "bg-slate-800 text-orange-300" : "text-slate-400"
              }`}
            >
              {t}
              {t === "cart" && count > 0 && (
                <span className="rounded-full bg-[#FF5722] px-1.5 text-xs text-white">{count}</span>
              )}
              {t === "orders" && active.length > 0 && (
                <span className="size-2 animate-pulse rounded-full bg-emerald-400" aria-label="Active order" />
              )}
            </button>
          ))}
          <button onClick={onClose} aria-label="Close panel" className="p-2 text-slate-400 lg:hidden">
            <X size={18} />
          </button>
        </div>

        <div className="flex-1 overflow-y-auto p-3">
          {tab === "cart" ? (
            <CartPanel {...cartProps} />
          ) : (
            <div className="space-y-3">
              {cartProps.notice?.ok && (
                <p role="status" className="rounded-lg bg-emerald-500/10 p-2 text-xs text-emerald-200">
                  {cartProps.notice.text}
                </p>
              )}
              {favorite && (
                <button disabled={cartProps.busy} onClick={() => onUsual(favorite)} className={`${primaryButton} w-full`}>
                  <RotateCcw size={15} /> Order My Usual
                </button>
              )}
              {!orders.length && (
                <p className="rounded-xl border border-dashed border-slate-700 p-5 text-center text-sm text-slate-400">
                  No orders yet. Your live tracking will appear here.
                </p>
              )}
              {active.map((o) => (
                <OrderCard key={o.id} order={o} onCancel={onCancel} busy={cartProps.busy} />
              ))}
              {past.length > 0 && <h3 className="pt-2 text-xs font-semibold text-slate-500 uppercase">Past orders</h3>}
              {past.map((o) => (
                <details key={o.id} className="rounded-lg border border-slate-800 p-2 text-sm">
                  <summary className="flex cursor-pointer justify-between gap-2">
                    <span className="truncate">{o.restaurant.name}</span>
                    <span className="shrink-0 text-xs text-slate-400">
                      {o.status.toLowerCase()} · {rupees(o.total_amount)}
                    </span>
                  </summary>
                  <div className="pt-2">
                    <OrderCard order={o} onCancel={onCancel} busy={cartProps.busy} />
                  </div>
                </details>
              ))}
            </div>
          )}
        </div>
      </aside>
    </>
  );
}
