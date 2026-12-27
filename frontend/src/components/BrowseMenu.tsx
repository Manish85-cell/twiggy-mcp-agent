"use client";

import { ArrowRight, Clock, Search, Star, Store } from "lucide-react";
import { useEffect, useState } from "react";
import { ApiError, Cart, RestaurantHit, listRestaurants } from "@/lib/api";
import MenuView from "./MenuView";
import { ghostButton, inputClass } from "./ui";

const CUISINES = [
  "All", "North Indian", "South Indian", "Biryani", "Chinese", "Street Food", "Healthy", "Seafood", "Desserts",
];

export type AddDish = (dishId: string, quantity: number, replaceCart: boolean) => Promise<ApiError | null>;

interface Props {
  token: string;
  city: string;
  cart: Cart | null;
  busy: boolean;
  onAdd: AddDish;
  onUnauthorized: (error: ApiError) => void;
}

export default function BrowseMenu({ token, city, cart, busy, onAdd, onUnauthorized }: Props) {
  const [selected, setSelected] = useState<string | null>(null);
  const [search, setSearch] = useState("");
  const [query, setQuery] = useState("");
  const [cuisine, setCuisine] = useState("All");
  const [results, setResults] = useState<RestaurantHit[] | null>(null);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const timer = setTimeout(() => setQuery(search.trim()), 300);
    return () => clearTimeout(timer);
  }, [search]);

  useEffect(() => {
    let current = true; // ignore answers to older searches
    setResults(null);
    setError("");
    listRestaurants(token, {
      query,
      cuisine: cuisine === "All" ? undefined : cuisine,
      include_closed: false,
      limit: 30,
    })
      .then((data) => current && setResults(data))
      .catch((e: ApiError) => {
        if (!current) return;
        if (e.status === 401) onUnauthorized(e);
        else setError(e.message);
      });
    return () => {
      current = false;
    };
  }, [token, query, cuisine, attempt, onUnauthorized]);

  if (selected)
    return (
      <MenuView
        key={selected}
        token={token}
        restaurantId={selected}
        cart={cart}
        busy={busy}
        onAdd={onAdd}
        onBack={() => setSelected(null)}
        onUnauthorized={onUnauthorized}
      />
    );

  const current = cart?.items.length ? cart.restaurant : null;

  return (
    <div className="mx-auto max-w-4xl space-y-4 py-4">
      {current && (
        <button
          onClick={() => setSelected(current.id)}
          className="flex w-full items-center justify-between gap-2 rounded-xl border border-orange-500/40 bg-orange-500/10 px-4 py-3 text-left text-sm"
        >
          <span>
            Ordering from <strong>{current.name}</strong>
          </span>
          <span className="flex shrink-0 items-center gap-1 text-orange-300">
            Open full menu <ArrowRight size={15} />
          </span>
        </button>
      )}

      <div className="relative">
        <Search size={16} className="absolute top-2.5 left-3 text-slate-500" />
        <input
          className={`${inputClass} pl-9`}
          value={search}
          maxLength={100}
          onChange={(e) => setSearch(e.target.value)}
          placeholder={`Search restaurants or dishes in ${city}...`}
          aria-label="Search restaurants or dishes"
        />
      </div>
      <div className="flex gap-1.5 overflow-x-auto pb-1">
        {CUISINES.map((c) => (
          <button
            key={c}
            aria-pressed={cuisine === c}
            onClick={() => setCuisine(c)}
            className={`shrink-0 rounded-full border px-3 py-1 text-xs ${
              cuisine === c ? "border-[#FF5722] bg-[#FF5722] text-white" : "border-slate-700 text-slate-300 hover:border-orange-500/60"
            }`}
          >
            {c}
          </button>
        ))}
      </div>

      {error ? (
        <div role="alert" className="rounded-xl border border-rose-500/40 p-5 text-center text-sm text-rose-300">
          <p>{error}</p>
          <button onClick={() => setAttempt(attempt + 1)} className={`${ghostButton} mt-3`}>Try again</button>
        </div>
      ) : results === null ? (
        <div className="grid gap-3 sm:grid-cols-2" role="status" aria-label="Loading restaurants">
          {[0, 1, 2, 3].map((i) => (
            <div key={i} className="h-28 animate-pulse rounded-xl border border-slate-800 bg-slate-900/70" />
          ))}
        </div>
      ) : !results.length ? (
        <div className="rounded-xl border border-dashed border-slate-700 p-8 text-center">
          <Store className="mx-auto text-slate-600" size={30} />
          <p className="mt-2 font-semibold">No safe restaurants match</p>
          <p className="mx-auto mt-1 max-w-sm text-sm text-slate-400">
            Closed restaurants and those with no dish safe for your diet and allergies are hidden. Try another cuisine
            or search.
          </p>
        </div>
      ) : (
        <ul className="grid gap-3 sm:grid-cols-2">
          {results.map((r) => (
            <li key={r.id}>
              <button
                onClick={() => setSelected(r.id)}
                className="h-full w-full rounded-xl border border-slate-800 bg-slate-900/70 p-3 text-left text-sm transition hover:border-orange-500/70"
              >
                <span className="flex items-start justify-between gap-2">
                  <span className="font-semibold">{r.name}</span>
                  <span className="flex shrink-0 items-center gap-1 text-amber-300">
                    <Star size={13} fill="currentColor" /> {r.rating.toFixed(1)}
                  </span>
                </span>
                <span className="mt-1 flex flex-wrap items-center gap-2 text-xs text-slate-400">
                  <span className="rounded-full bg-orange-500/15 px-2 py-0.5 text-orange-300">{r.cuisine}</span>
                  <span className="flex items-center gap-1"><Clock size={11} /> ~{r.eta_minutes} min</span>
                  <span aria-label={`Price band ${r.price_band} of 4`}>{"₹".repeat(r.price_band)}</span>
                </span>
                <span className="mt-2 flex flex-wrap gap-1">
                  {[...new Set(r.matching_dishes.map((d) => d.name))].slice(0, 3).map((name) => (
                    <span key={name} className="rounded-md bg-slate-800 px-2 py-0.5 text-[11px] text-slate-300">{name}</span>
                  ))}
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
