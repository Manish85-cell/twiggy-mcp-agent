"use client";

import { AlertTriangle, ArrowLeft, Check, Clock, Minus, Plus, ShieldCheck, Star, Store } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { ApiError, Cart, Menu, MenuDish, allergenLabel, getRestaurantMenu, rupees } from "@/lib/api";
import type { AddDish } from "./BrowseMenu";
import { Dialog, ghostButton, inputClass, primaryButton } from "./ui";

const MARKS = {
  veg: { label: "Veg", border: "border-emerald-500", dot: "bg-emerald-500" },
  egg: { label: "Egg", border: "border-amber-400", dot: "bg-amber-400" },
  nonveg: { label: "Non-Veg", border: "border-rose-500", dot: "bg-rose-500" },
};

interface Props {
  token: string;
  restaurantId: string;
  cart: Cart | null;
  busy: boolean;
  onAdd: AddDish;
  onBack: () => void;
  onUnauthorized: (error: ApiError) => void;
}

export default function MenuView({ token, restaurantId, cart, busy, onAdd, onBack, onUnauthorized }: Props) {
  const [menu, setMenu] = useState<Menu | null>(null);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  const [search, setSearch] = useState("");
  const [safeOnly, setSafeOnly] = useState(true);
  const [quantities, setQuantities] = useState<Record<string, number>>({});
  const [added, setAdded] = useState("");
  const [failure, setFailure] = useState<{ dishId: string; text: string } | null>(null);
  const [conflict, setConflict] = useState<MenuDish | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);

  useEffect(() => {
    let current = true;
    setError("");
    getRestaurantMenu(token, restaurantId, { safe_only: false })
      .then((data) => current && setMenu(data))
      .catch((e: ApiError) => {
        if (!current) return;
        if (e.status === 401) onUnauthorized(e);
        else setError(e.message);
      });
    return () => {
      current = false;
    };
  }, [token, restaurantId, attempt, onUnauthorized]);

  useEffect(() => () => clearTimeout(timer.current), []);

  const quantityOf = (id: string) => quantities[id] ?? 1;
  const setQuantity = (id: string, value: number) =>
    setQuantities((all) => ({ ...all, [id]: Math.min(10, Math.max(1, value)) }));

  async function add(dish: MenuDish, replaceCart = false) {
    setFailure(null);
    setConflict(null);
    const problem = await onAdd(dish.id, quantityOf(dish.id), replaceCart);
    if (!problem) {
      setAdded(dish.id);
      clearTimeout(timer.current);
      timer.current = setTimeout(() => setAdded(""), 1800);
    } else if (problem.code?.startsWith("DIFFERENT_RESTAURANT")) {
      setConflict(dish);
    } else {
      setFailure({ dishId: dish.id, text: problem.message });
    }
  }

  const back = (
    <button onClick={onBack} className={ghostButton}>
      <ArrowLeft size={14} /> All restaurants
    </button>
  );

  if (!menu)
    return (
      <div className="mx-auto max-w-4xl space-y-3 py-4">
        {back}
        {error ? (
          <div role="alert" className="text-sm text-rose-300">
            {error}{" "}
            <button onClick={() => setAttempt(attempt + 1)} className="underline">Try again</button>
          </div>
        ) : (
          <div className="grid gap-2 sm:grid-cols-2" role="status" aria-label="Loading menu">
            {[0, 1, 2, 3].map((i) => (
              <div key={i} className="h-28 animate-pulse rounded-xl bg-slate-900/70" />
            ))}
          </div>
        )}
      </div>
    );

  const { restaurant } = menu;
  const needle = search.trim().toLowerCase();
  const dishes = menu.dishes.filter(
    (d) => (!safeOnly || d.is_safe_for_user) && (!needle || d.name.toLowerCase().includes(needle)),
  );
  const etas = menu.dishes.filter((d) => d.is_safe_for_user).map((d) => d.eta_minutes);
  const sharedCart = cart?.items.some((i) => i.added_by);

  return (
    <div className="mx-auto max-w-4xl space-y-3 py-4">
      {back}
      <header>
        <h2 className="flex items-center gap-2 text-xl font-bold">
          <Store size={18} className="text-orange-400" /> {restaurant.name}
        </h2>
        <p className="mt-1 flex flex-wrap items-center gap-2 text-xs text-slate-400">
          <span className="rounded-full bg-orange-500/15 px-2 py-0.5 text-orange-300">{restaurant.cuisine}</span>
          <span className="flex items-center gap-1 text-amber-300">
            <Star size={12} fill="currentColor" /> {restaurant.rating.toFixed(1)}
          </span>
          {etas.length > 0 && (
            <span className="flex items-center gap-1"><Clock size={12} /> ~{Math.min(...etas)} min</span>
          )}
          {!restaurant.is_open && <span className="text-rose-300">Closed now</span>}
        </p>
        {restaurant.about && <p className="mt-1 text-sm text-slate-400">{restaurant.about}</p>}
      </header>

      <div className="flex flex-wrap items-center gap-3">
        <input
          className={`${inputClass} min-w-48 flex-1`}
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder="Search dishes..."
          aria-label="Search dishes"
        />
        <button
          role="switch"
          aria-checked={safeOnly}
          onClick={() => setSafeOnly(!safeOnly)}
          className="flex items-center gap-2 text-xs text-slate-300"
        >
          <span className={`flex h-5 w-9 items-center rounded-full p-0.5 transition ${safeOnly ? "bg-emerald-600" : "bg-slate-700"}`}>
            <span className={`size-4 rounded-full bg-white transition ${safeOnly ? "translate-x-4" : ""}`} />
          </span>
          <ShieldCheck size={14} className="text-emerald-400" /> Safe for my profile only
        </button>
      </div>

      {!dishes.length && (
        <p className="rounded-xl border border-dashed border-slate-700 p-6 text-center text-sm text-slate-400">
          {safeOnly ? "No safe dishes match. Turn the toggle off to see why others are blocked." : "No dishes match."}
        </p>
      )}

      <ul className="grid gap-2 sm:grid-cols-2">
        {dishes.map((dish) => {
          const mark = MARKS[dish.veg_type];
          const quantity = quantityOf(dish.id);
          const blocked = !dish.is_safe_for_user || !restaurant.is_open;
          return (
            <li key={dish.id} className="flex flex-col rounded-xl border border-slate-800 bg-slate-900/70 p-3 text-sm">
              <div className={dish.is_safe_for_user ? "" : "opacity-50"}>
                <p className="flex items-center gap-2 font-medium">
                  <span title={mark.label} aria-label={mark.label} role="img"
                    className={`flex size-3.5 shrink-0 items-center justify-center border ${mark.border}`}>
                    <span className={`size-1.5 rounded-full ${mark.dot}`} />
                  </span>
                  {dish.name}
                  {dish.jain_friendly && (
                    <span className="rounded-full bg-emerald-500/15 px-1.5 text-[10px] text-emerald-300">Jain</span>
                  )}
                </p>
                <p className="mt-0.5 text-xs text-slate-400">{rupees(dish.price)} · spice {dish.spice_level}/5</p>
                {dish.allergens.length > 0 && (
                  <p className="mt-1 flex flex-wrap gap-1">
                    {dish.allergens.map((a) => (
                      <span key={a} className="rounded-full border border-slate-700 px-2 text-[10px] capitalize text-slate-400">
                        {allergenLabel(a)}
                      </span>
                    ))}
                  </p>
                )}
              </div>
              {dish.safety_warnings.map((warning) => (
                <p key={warning} className="mt-2 flex gap-1.5 rounded-lg bg-rose-500/10 px-2 py-1 text-[11px] text-rose-200">
                  <AlertTriangle size={12} className="mt-0.5 shrink-0" /> {warning}
                </p>
              ))}
              <div className="mt-auto flex items-center gap-2 pt-2">
                <button aria-label={`Less ${dish.name}`} disabled={blocked || quantity <= 1} onClick={() => setQuantity(dish.id, quantity - 1)}
                  className="rounded border border-slate-700 p-1 disabled:opacity-40">
                  <Minus size={13} />
                </button>
                <span className="w-5 text-center">{quantity}</span>
                <button aria-label={`More ${dish.name}`} disabled={blocked || quantity >= 10} onClick={() => setQuantity(dish.id, quantity + 1)}
                  className="rounded border border-slate-700 p-1 disabled:opacity-40">
                  <Plus size={13} />
                </button>
                {added === dish.id && (
                  <span role="status" className="ml-auto flex items-center gap-1 text-xs text-emerald-300">
                    <Check size={13} /> Added!
                  </span>
                )}
                <button disabled={blocked || busy} onClick={() => add(dish)}
                  className={`${primaryButton} px-4 py-1 ${added === dish.id ? "" : "ml-auto"}`}>
                  Add
                </button>
              </div>
              {failure?.dishId === dish.id && <p role="alert" className="mt-2 text-xs text-rose-300">{failure.text}</p>}
            </li>
          );
        })}
      </ul>

      {conflict && (
        <Dialog title="Replace your cart?" onClose={() => setConflict(null)}>
          <p className="text-sm text-slate-300">
            Your cart has items from <strong>{cart?.restaurant?.name ?? "another restaurant"}</strong>. Replace cart and
            add <strong>{conflict.name}</strong>?
          </p>
          {sharedCart && (
            <p className="mt-2 text-xs text-amber-300">This also removes the dishes your friends added.</p>
          )}
          <div className="mt-4 flex justify-end gap-2">
            <button onClick={() => setConflict(null)} className={ghostButton}>Cancel</button>
            <button disabled={busy} onClick={() => add(conflict, true)} className={primaryButton}>Replace Cart</button>
          </div>
        </Dialog>
      )}
    </div>
  );
}
