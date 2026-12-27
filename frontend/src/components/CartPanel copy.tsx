"use client";

import { AlertTriangle, Minus, Plus, ShieldCheck, ShoppingCart, Store, Trash2, Users, Zap } from "lucide-react";
import { Cart, CartLine, CheckoutPreview, Profile, allergenLabel, rupees } from "@/lib/api";
import CheckoutCard from "./CheckoutCard";
import { ghostButton, primaryButton } from "./ui";

interface Props {
  cart: Cart | null;
  profile: Profile;
  busy: boolean;
  groupActive: boolean;
  setQty: (dishId: string, quantity: number) => void;
  clear: () => void;
  checkout: () => void;
  preview: CheckoutPreview | null;
  confirmOrder: (confirmHighValue: boolean) => void;
  cancelPreview: () => void;
  notice: { ok: boolean; text: string } | null;
  startGroup: () => void;
}

export default function CartPanel({
  cart, profile, busy, groupActive, setQty, clear, checkout, preview, confirmOrder, cancelPreview, notice, startGroup,
}: Props) {
  const noticeLine = notice && (
    <p
      role={notice.ok ? "status" : "alert"}
      className={`rounded-lg p-2 text-xs ${notice.ok ? "bg-emerald-500/10 text-emerald-200" : "bg-rose-500/10 text-rose-200"}`}
    >
      {notice.text}
    </p>
  );

  const groupBanner = groupActive && (
    <p className="flex items-center gap-2 rounded-lg bg-orange-500/10 p-2 text-xs text-orange-200">
      <Users size={14} /> Group link open. Friends’ items appear here within a few seconds.
    </p>
  );

  if (!cart?.items.length)
    return (
      <div className="space-y-3">
        {noticeLine}
        {groupBanner}
        <div className="rounded-xl border border-dashed border-slate-700 p-5 text-center">
          <ShoppingCart className="mx-auto text-slate-600" size={32} />
          <p className="mt-2 font-semibold">Your cart is empty</p>
          <ul className="mt-3 space-y-2 text-left text-xs text-slate-400">
            <li className="flex gap-2">
              <Store size={14} className="shrink-0 text-orange-400" /> A cart holds dishes from one restaurant.
            </li>
            <li className="flex gap-2">
              <ShieldCheck size={14} className="shrink-0 text-emerald-400" />
              {profile.allergens.length
                ? `Dishes with ${profile.allergens.map(allergenLabel).join(", ")} are blocked.`
                : "Your diet rules are checked on every dish."}
            </li>
          </ul>
          <button onClick={startGroup} className={`${ghostButton} mt-4 w-full`}>
            <Users size={14} /> Start a Group Order
          </button>
        </div>
      </div>
    );

  // One row per dish: the server sets a dish's quantity across everyone who added it.
  const dishes = new Map<string, CartLine[]>();
  for (const line of cart.items) dishes.set(line.dish_id, [...(dishes.get(line.dish_id) ?? []), line]);

  const budget = profile.default_budget;
  const over = cart.total_amount > budget;
  const percent = Math.min(100, (cart.total_amount / budget) * 100);
  const stepper = "rounded-md border border-slate-700 p-1 hover:bg-slate-800 disabled:opacity-40";

  return (
    <div className="space-y-3">
      {noticeLine}
      {groupBanner}
      <h3 className="flex items-center gap-2 font-semibold">
        <Store size={16} className="text-orange-400" /> {cart.restaurant?.name}
      </h3>
      <ul className="space-y-2">
        {[...dishes.entries()].map(([id, lines]) => {
          const quantity = lines.reduce((n, l) => n + l.quantity, 0);
          const shared = lines.some((l) => l.added_by);
          return (
            <li key={id} className="rounded-lg border border-slate-800 bg-slate-900/70 p-2 text-sm">
              <div className="flex justify-between gap-2">
                <span>{lines[0].name}</span>
                <span className="shrink-0">{rupees(lines.reduce((n, l) => n + l.line_total, 0))}</span>
              </div>
              {shared && (
                <div className="mt-1 flex flex-wrap gap-1">
                  {lines.map((l) => (
                    <span key={l.added_by ?? "host"} className="rounded-full bg-sky-500/15 px-2 py-0.5 text-[10px] text-sky-200">
                      {l.added_by ?? "You"} × {l.quantity}
                    </span>
                  ))}
                </div>
              )}
              <div className="mt-2 flex items-center gap-2">
                <button className={stepper} disabled={busy} aria-label={`Remove one ${lines[0].name}`} onClick={() => setQty(id, quantity - 1)}>
                  <Minus size={13} />
                </button>
                <span className="w-6 text-center">{quantity}</span>
                <button className={stepper} disabled={busy || quantity >= 50} aria-label={`Add one ${lines[0].name}`} onClick={() => setQty(id, quantity + 1)}>
                  <Plus size={13} />
                </button>
                <span className="ml-auto text-xs text-slate-500">{rupees(lines[0].unit_price)} each</span>
              </div>
            </li>
          );
        })}
      </ul>

      <div>
        <div className="mb-1 flex justify-between text-xs">
          <span className={over ? "text-amber-300" : "text-slate-400"}>
            {over ? `${rupees(cart.total_amount - budget)} over budget` : `${rupees(budget - cart.total_amount)} left`}
          </span>
          <span className="text-slate-400">Budget {rupees(budget)}</span>
        </div>
        <div className="h-2 overflow-hidden rounded-full bg-slate-800" role="progressbar" aria-label="Budget used"
          aria-valuemin={0} aria-valuemax={budget} aria-valuenow={Math.min(cart.total_amount, budget)}>
          <div className={`h-full ${over ? "bg-amber-400" : "bg-emerald-500"}`} style={{ width: `${percent}%` }} />
        </div>
      </div>

      {cart.total_amount > 2000 && (
        <p role="alert" className="flex gap-2 rounded-lg border border-rose-500/50 bg-rose-500/10 p-2 text-xs text-rose-200">
          <AlertTriangle size={16} className="shrink-0" /> Over ₹2,000. Genie will ask you to re-confirm this order.
        </p>
      )}
      <div className="flex justify-between border-t border-slate-800 pt-2 font-semibold">
        <span>Total</span>
        <span>{rupees(cart.total_amount)}</span>
      </div>
      {preview ? (
        <CheckoutCard key={preview.confirmation_id} preview={preview} busy={busy} onConfirm={confirmOrder} onCancel={cancelPreview} />
      ) : (
        <button disabled={busy} onClick={checkout} className={`${primaryButton} w-full flex-col gap-0`}>
          <span>Preview &amp; Checkout</span>
          <span className="flex items-center gap-1 text-[11px] font-normal opacity-90">
            <Zap size={11} /> Instant · No AI wait
          </span>
        </button>
      )}
      <button disabled={busy} onClick={clear} className={`${ghostButton} w-full text-slate-400`}>
        <Trash2 size={14} /> Clear Cart
      </button>
    </div>
  );
}
