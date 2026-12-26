"use client";

import { ChevronRight, LoaderCircle, MapPin, ShieldCheck, Sparkles, UtensilsCrossed } from "lucide-react";
import { FormEvent, useState } from "react";
import { Diet, allergenLabel, api, dietLabel } from "@/lib/api";
import ProfileFields, { ProfileForm } from "./ProfileFields";
import { inputClass, primaryButton } from "./ui";

interface Demo {
  city: string;
  diet: Diet;
  allergens: string[];
  budget: number;
  note: string;
}

const DEMOS: Demo[] = [
  { city: "Bengaluru", diet: "veg", allergens: ["peanut"], budget: 300, note: "Spicy veg, fast" },
  { city: "Mumbai", diet: "jain", allergens: [], budget: 500, note: "Light Jain lunch" },
  { city: "Chennai", diet: "nonveg", allergens: ["shellfish"], budget: 500, note: "Try the prawn trap" },
  { city: "Hyderabad", diet: "veg", allergens: [], budget: 400, note: "Office bulk test" },
  { city: "Delhi", diet: "jain", allergens: ["gluten"], budget: 450, note: "Jain and gluten free" },
  { city: "Pune", diet: "veg", allergens: ["soy"], budget: 350, note: "Allergy refusal" },
];

export default function AuthScreen({
  notice,
  onSignedIn,
}: {
  notice?: string;
  onSignedIn: (token: string) => void;
}) {
  const [tab, setTab] = useState<"login" | "signup">("login");
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [demoError, setDemoError] = useState("");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [form, setForm] = useState<ProfileForm>({
    city: "Bengaluru",
    address: "",
    diet: "veg",
    allergens: [],
    budget: "500",
  });

  async function demo(d: Demo) {
    setBusy(d.city);
    setDemoError("");
    try {
      const data = await api<{ token: string }>("/api/eval/token", undefined, "POST", {
        city: d.city,
        diet: d.diet,
        allergens: d.allergens,
        budget: d.budget,
      });
      onSignedIn(data.token);
    } catch (e) {
      setDemoError((e as Error).message);
      setBusy("");
    }
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy("form");
    setError("");
    try {
      const body =
        tab === "login"
          ? { email, password }
          : {
              email,
              password,
              name,
              city: form.city,
              diet: form.diet,
              allergens: form.allergens,
              default_budget: Number(form.budget),
              ...(form.address.trim() ? { address: form.address.trim() } : {}),
            };
      const data = await api<{ token: string }>(`/api/auth/${tab}`, undefined, "POST", body);
      onSignedIn(data.token);
    } catch (e) {
      setError((e as Error).message);
      setBusy("");
    }
  }

  return (
    <main className="glow min-h-dvh px-4 py-8">
      <div className="mx-auto max-w-5xl">
        <header className="mb-6 text-center">
          <span className="inline-flex items-center gap-2 rounded-full border border-orange-500/30 bg-orange-500/10 px-3 py-1 text-xs text-orange-300">
            <ShieldCheck size={14} /> Diet, allergy and confirmation rules enforced in code
          </span>
          <h1 className="mt-3 flex items-center justify-center gap-2 text-3xl font-bold sm:text-4xl">
            <UtensilsCrossed className="text-[#FF5722]" /> Twiggy Genie
          </h1>
          <p className="mt-2 text-slate-400">Order food by chatting or speaking, in English or Hinglish.</p>
        </header>
        {notice && <p className="mb-4 rounded-lg bg-amber-500/10 p-3 text-center text-sm text-amber-200">{notice}</p>}

        <div className="grid gap-5 lg:grid-cols-[1.15fr_1fr]">
          <section className="rounded-2xl border border-slate-800 bg-slate-900/70 p-5">
            <h2 className="mb-3 flex items-center gap-2 font-semibold">
              <Sparkles size={16} className="text-orange-400" /> 1-click demo profiles
            </h2>
            <div className="grid gap-3 sm:grid-cols-2">
              {DEMOS.map((d) => (
                <button
                  key={d.city}
                  disabled={!!busy}
                  onClick={() => demo(d)}
                  className="group rounded-xl border border-slate-800 bg-slate-950/60 p-3 text-left transition hover:border-orange-500/70 hover:shadow-lg hover:shadow-orange-500/10 disabled:opacity-60"
                >
                  <span className="flex items-center justify-between font-semibold">
                    <span className="flex items-center gap-1.5">
                      <MapPin size={14} className="text-orange-400" />
                      {d.city}
                    </span>
                    {busy === d.city ? (
                      <LoaderCircle size={16} className="animate-spin text-orange-400" />
                    ) : (
                      <ChevronRight size={16} className="text-slate-600 group-hover:text-orange-400" />
                    )}
                  </span>
                  <span className="mt-2 flex flex-wrap gap-1 text-[11px]">
                    <span className="rounded-full bg-emerald-500/15 px-2 py-0.5 text-emerald-300">{dietLabel(d.diet)}</span>
                    {d.allergens.map((a) => (
                      <span key={a} className="rounded-full bg-rose-500/15 px-2 py-0.5 text-rose-300">
                        No {allergenLabel(a)}
                      </span>
                    ))}
                    <span className="rounded-full bg-amber-500/15 px-2 py-0.5 text-amber-300">₹{d.budget}</span>
                  </span>
                  <span className="mt-2 block text-xs text-slate-500">{d.note}</span>
                </button>
              ))}
            </div>
            {demoError && <p role="alert" className="mt-3 text-sm text-rose-300">{demoError}</p>}
          </section>

          <section className="rounded-2xl border border-slate-800 bg-slate-900/70 p-5">
            <div className="mb-4 grid grid-cols-2 gap-1 rounded-lg bg-slate-950/70 p-1">
              {(["login", "signup"] as const).map((t) => (
                <button
                  key={t}
                  onClick={() => {
                    setTab(t);
                    setError("");
                  }}
                  className={`rounded-md py-2 text-sm font-medium ${
                    tab === t ? "bg-slate-800 text-orange-300" : "text-slate-400"
                  }`}
                >
                  {t === "login" ? "Sign In" : "Create Account"}
                </button>
              ))}
            </div>
            <form onSubmit={submit} className="space-y-3">
              {tab === "signup" && (
                <input className={inputClass} required maxLength={120} placeholder="Your name" autoComplete="name"
                  value={name} onChange={(e) => setName(e.target.value)} />
              )}
              <input className={inputClass} required type="email" placeholder="Email" autoComplete="email"
                value={email} onChange={(e) => setEmail(e.target.value)} />
              <input className={inputClass} required type="password"
                minLength={tab === "signup" ? 8 : undefined}
                placeholder={tab === "signup" ? "Password (8+ characters)" : "Password"}
                autoComplete={tab === "signup" ? "new-password" : "current-password"}
                value={password} onChange={(e) => setPassword(e.target.value)} />
              {tab === "signup" && <ProfileFields value={form} onChange={setForm} />}
              {error && <p role="alert" className="text-sm text-rose-300">{error}</p>}
              <button className={`${primaryButton} w-full`} disabled={!!busy}>
                {busy === "form" && <LoaderCircle size={16} className="animate-spin" />}
                {tab === "login" ? "Sign In" : "Create Account"}
              </button>
            </form>
          </section>
        </div>
      </div>
    </main>
  );
}
