"use client";

import { ALLERGENS, CITIES, DIETS, Diet, allergenLabel } from "@/lib/api";
import { inputClass } from "./ui";

export interface ProfileForm {
  city: string;
  address: string;
  diet: Diet;
  allergens: string[];
  budget: string;
}

export default function ProfileFields({
  value,
  onChange,
}: {
  value: ProfileForm;
  onChange: (next: ProfileForm) => void;
}) {
  const set = (patch: Partial<ProfileForm>) => onChange({ ...value, ...patch });
  // Keep allergens saved elsewhere (e.g. "sesame") visible so they are never silently dropped.
  const options = [...ALLERGENS, ...value.allergens.filter((a) => !ALLERGENS.includes(a))];

  return (
    <div className="space-y-3">
      <div className="grid grid-cols-2 gap-3">
        <label className="text-xs text-slate-400">
          City
          <select
            className={`${inputClass} mt-1`}
            value={value.city}
            onChange={(e) => set({ city: e.target.value, address: "" })}
          >
            {CITIES.map((c) => (
              <option key={c}>{c}</option>
            ))}
          </select>
        </label>
        <label className="text-xs text-slate-400">
          Budget (₹)
          <input
            className={`${inputClass} mt-1`}
            type="number"
            min={1}
            required
            value={value.budget}
            onChange={(e) => set({ budget: e.target.value })}
          />
        </label>
      </div>
      <label className="block text-xs text-slate-400">
        Delivery address
        <input
          className={`${inputClass} mt-1`}
          value={value.address}
          placeholder={`Default address in ${value.city}`}
          onChange={(e) => set({ address: e.target.value })}
        />
      </label>
      <div>
        <p className="mb-1 text-xs text-slate-400">Diet</p>
        <div className="grid grid-cols-4 gap-1 rounded-lg bg-slate-950/70 p-1">
          {DIETS.map((d) => (
            <button
              type="button"
              key={d.value}
              aria-pressed={value.diet === d.value}
              onClick={() => set({ diet: d.value })}
              className={`rounded-md py-1.5 text-xs ${
                value.diet === d.value ? "bg-[#FF5722] font-semibold text-white" : "text-slate-300 hover:bg-slate-800"
              }`}
            >
              {d.label}
            </button>
          ))}
        </div>
      </div>
      <div>
        <p className="mb-1 text-xs text-slate-400">Allergens to block</p>
        <div className="flex flex-wrap gap-1.5">
          {options.map((a) => {
            const on = value.allergens.includes(a);
            return (
              <button
                type="button"
                key={a}
                aria-pressed={on}
                onClick={() =>
                  set({ allergens: on ? value.allergens.filter((x) => x !== a) : [...value.allergens, a] })
                }
                className={`rounded-full border px-3 py-1 text-xs capitalize ${
                  on ? "border-rose-500 bg-rose-500/15 text-rose-200" : "border-slate-700 text-slate-300"
                }`}
              >
                {allergenLabel(a)}
              </button>
            );
          })}
        </div>
      </div>
    </div>
  );
}
