"use client";

import { CloudSun, Flame, IceCreamCone, RotateCcw, Salad, ShieldCheck, UtensilsCrossed, Wallet } from "lucide-react";
import { ChatContext, Profile, allergenLabel, dietLabel, rupees } from "@/lib/api";

function chipIcon(chip: string) {
  const text = chip.toLowerCase();
  if (text.includes("usual")) return RotateCcw;
  if (text.includes("spicy")) return Flame;
  if (text.includes("dessert")) return IceCreamCone;
  if (text.includes("light")) return Salad;
  if (text.includes("₹")) return Wallet;
  return UtensilsCrossed;
}

export default function WelcomeHero({
  profile,
  context,
  onPick,
  busy,
}: {
  profile: Profile;
  context: ChatContext | null;
  onPick: (text: string) => void;
  busy: boolean;
}) {
  const usual = context?.has_past_orders ? context.preferences?.favorite_restaurants?.[0]?.name : undefined;
  return (
    <div className="flex min-h-full flex-col items-center justify-center py-6 text-center">
      <div className="mb-3 rounded-2xl bg-orange-500/15 p-3 text-[#FF5722] shadow-lg shadow-orange-500/10">
        <UtensilsCrossed size={28} />
      </div>
      <h2 className="text-2xl font-bold sm:text-3xl">What are you craving?</h2>
      <p className="mt-2 flex items-center gap-1.5 text-sm text-slate-300">
        <ShieldCheck size={15} className="shrink-0 text-emerald-400" />
        Ordering safely in {profile.city} · {dietLabel(profile.diet)} diet · {rupees(profile.default_budget)} budget
        {profile.allergens.length > 0 && ` · no ${profile.allergens.map(allergenLabel).join(", ")}`}
      </p>
      {context?.weather && (
        <p className="mt-3 flex max-w-md items-center gap-2 rounded-lg bg-sky-500/10 px-3 py-2 text-xs text-sky-200">
          <CloudSun size={15} className="shrink-0" />
          {context.meal_period}, {Math.round(context.weather.temperature_c)}°C. {context.weather.suggestion}
        </p>
      )}
      {usual && (
        <span className="mt-3 inline-flex items-center gap-1 rounded-full bg-amber-500/15 px-3 py-1 text-xs text-amber-200">
          <RotateCcw size={12} /> Your usual: {usual}
        </span>
      )}
      <div className="mt-6 grid w-full max-w-xl grid-cols-2 gap-3">
        {context?.chips.map((chip) => {
          const Icon = chipIcon(chip);
          return (
            <button
              key={chip}
              disabled={busy}
              onClick={() => onPick(chip)}
              className="rounded-xl border border-slate-800 bg-slate-900/70 p-3 text-left text-sm transition hover:-translate-y-0.5 hover:border-orange-500/70 hover:bg-slate-900 disabled:opacity-50"
            >
              <Icon size={18} className="mb-2 text-orange-400" />
              {chip}
            </button>
          );
        })}
      </div>
    </div>
  );
}
