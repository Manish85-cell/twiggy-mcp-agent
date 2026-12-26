"use client";

import { LoaderCircle, Minus, Plus, ShieldCheck, Store, UtensilsCrossed } from "lucide-react";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { Any, ApiError, allergenLabel, api, dietLabel, rupees } from "@/lib/api";
import { inputClass, primaryButton } from "@/components/ui";
import { load, save } from "@/lib/storage";

export default function GroupPage() {
  const { code } = useParams<{ code: string }>();
  const [group, setGroup] = useState<Any>(null);
  const [name, setName] = useState("");
  const [quantities, setQuantities] = useState<Record<string, number>>({});
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);
  const [closed, setClosed] = useState("");
  const path = `/api/group-cart/${encodeURIComponent(code)}`;

  const refresh = useCallback(async () => {
    try {
      setGroup(await api(path));
      setClosed("");
    } catch (e) {
      if (e instanceof ApiError && e.status === 404) setClosed(e.message);
      else setMessage({ ok: false, text: (e as Error).message });
    }
  }, [path]);

  useEffect(() => {
    setName(load<string>("genie.participant") ?? "");
    refresh();
    const timer = setInterval(refresh, 5000);
    return () => clearInterval(timer);
  }, [refresh]);

  async function add(dish: Any) {
    if (!name.trim()) {
      setMessage({ ok: false, text: "Enter your name first." });
      return;
    }
    setBusy(true);
    setMessage(null);
    try {
      save("genie.participant", name.trim());
      await api(`${path}/items`, undefined, "POST", {
        participant_name: name.trim(),
        dish_id: dish.id,
        quantity: quantities[dish.id] ?? 1,
      });
      setMessage({ ok: true, text: `Added ${dish.name}.` });
      await refresh();
    } catch (e) {
      setMessage({ ok: false, text: (e as Error).message });
    } finally {
      setBusy(false);
    }
  }

  if (closed || !group)
    return (
      <main className="glow flex min-h-dvh flex-col items-center justify-center gap-3 p-6 text-center">
        <UtensilsCrossed className="text-[#FF5722]" size={32} />
        {closed ? (
          <p className="text-slate-300">{closed}</p>
        ) : message ? (
          <p role="alert" className="text-rose-300">{message.text}</p>
        ) : (
          <LoaderCircle className="animate-spin text-orange-400" />
        )}
      </main>
    );

  const sections: { id: string; title: string; dishes: Any[] }[] = group.menu
    ? [{ id: "menu", title: group.cart.restaurant?.name ?? "Menu", dishes: group.menu }]
    : group.open_restaurants.map((r: Any) => ({ id: r.id, title: `${r.name} · ${r.cuisine}`, dishes: r.matching_dishes }));

  return (
    <main className="glow min-h-dvh px-4 py-6">
      <div className="mx-auto grid max-w-5xl gap-5 lg:grid-cols-[1fr_20rem]">
        <header className="lg:col-span-2">
          <h1 className="flex items-center gap-2 text-2xl font-bold">
            <UtensilsCrossed className="text-[#FF5722]" /> {group.host_first_name}’s group order
          </h1>
          <p className="mt-2 flex flex-wrap items-center gap-1.5 text-sm text-slate-300">
            <ShieldCheck size={15} className="text-emerald-400" />
            {group.city} · {dietLabel(group.safety_rules.diet)} only
            {group.safety_rules.allergens.length > 0 &&
              ` · no ${group.safety_rules.allergens.map(allergenLabel).join(", ")}`}
          </p>
        </header>

        <aside className="h-fit rounded-xl border border-slate-800 bg-slate-900/80 p-4 lg:sticky lg:top-4 lg:order-last">
          <h2 className="font-semibold">Shared cart</h2>
          {!group.cart.items.length && <p className="mt-2 text-sm text-slate-400">Nothing yet. Add the first dish.</p>}
          <ul className="mt-2 space-y-2 text-sm">
            {group.cart.items.map((i: Any, k: number) => (
              <li key={k} className="flex justify-between gap-2">
                <span>
                  {i.quantity} × {i.name}
                  <span className="ml-1 rounded-full bg-sky-500/15 px-2 text-[10px] text-sky-200">{i.added_by ?? group.host_first_name}</span>
                </span>
                <span>{rupees(i.line_total)}</span>
              </li>
            ))}
          </ul>
          <p className="mt-3 flex justify-between border-t border-slate-800 pt-2 font-semibold">
            <span>Total</span>
            <span>{rupees(group.cart.total_amount)}</span>
          </p>
          <p className="mt-2 text-xs text-slate-500">{group.host_first_name} reviews and places the order.</p>
        </aside>

        <section className="space-y-4">
          <input className={inputClass} placeholder="Your name" aria-label="Your name" maxLength={40}
            value={name} onChange={(e) => setName(e.target.value)} />
          {message && (
            <p role="status" className={`text-sm ${message.ok ? "text-emerald-300" : "text-rose-300"}`}>{message.text}</p>
          )}
          {!sections.length && <p className="text-slate-400">No safe dishes are available right now.</p>}
          {sections.map((section) => (
            <div key={section.id}>
              <h2 className="mb-2 flex items-center gap-2 font-semibold">
                <Store size={16} className="text-orange-400" /> {section.title}
              </h2>
              <ul className="grid gap-2 sm:grid-cols-2">
                {section.dishes.map((dish: Any) => {
                  const quantity = quantities[dish.id] ?? 1;
                  const set = (q: number) => setQuantities({ ...quantities, [dish.id]: Math.min(10, Math.max(1, q)) });
                  return (
                    <li key={dish.id} className="rounded-xl border border-slate-800 bg-slate-900/70 p-3 text-sm">
                      <p className="font-medium">{dish.name}</p>
                      <p className="text-xs text-slate-400">{rupees(dish.price)} · spice {dish.spice_level}/5</p>
                      <div className="mt-2 flex items-center gap-2">
                        <button aria-label="Less" onClick={() => set(quantity - 1)} className="rounded border border-slate-700 p-1"><Minus size={13} /></button>
                        <span className="w-5 text-center">{quantity}</span>
                        <button aria-label="More" onClick={() => set(quantity + 1)} className="rounded border border-slate-700 p-1"><Plus size={13} /></button>
                        <button disabled={busy} onClick={() => add(dish)} className={`${primaryButton} ml-auto px-3 py-1`}>Add</button>
                      </div>
                    </li>
                  );
                })}
              </ul>
            </div>
          ))}
        </section>
      </div>
    </main>
  );
}
