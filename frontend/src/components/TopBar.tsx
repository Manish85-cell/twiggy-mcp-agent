"use client";

import { Ban, CloudSun, Leaf, LogOut, MapPin, Plug, Plus, ShoppingCart, User, Users, UtensilsCrossed, Wallet } from "lucide-react";
import { ReactNode } from "react";
import { ChatContext, Profile, allergenLabel, dietLabel, rupees } from "@/lib/api";

function Pill({ icon, tone, children }: { icon: ReactNode; tone: string; children: ReactNode }) {
  return (
    <span className={`inline-flex shrink-0 items-center gap-1 rounded-full border px-2.5 py-1 text-xs ${tone}`}>
      {icon}
      {children}
    </span>
  );
}

function Action({ icon, label, onClick, disabled }: { icon: ReactNode; label: string; onClick: () => void; disabled?: boolean }) {
  return (
    <button
      onClick={onClick}
      disabled={disabled}
      title={label}
      aria-label={label}
      className="inline-flex shrink-0 items-center gap-1.5 rounded-lg px-2 py-1.5 text-xs text-slate-300 hover:bg-slate-800 hover:text-white disabled:opacity-40"
    >
      {icon}
      <span className="hidden xl:inline">{label}</span>
    </button>
  );
}

interface Props {
  profile: Profile;
  context: ChatContext | null;
  busy: boolean;
  cartCount: number;
  onProfile: () => void;
  onGroup: () => void;
  onMcp: () => void;
  onNewChat: () => void;
  onSignOut: () => void;
  onPanel: () => void;
}

export default function TopBar(p: Props) {
  const { profile, context } = p;
  return (
    <header className="border-b border-slate-800 bg-slate-950/80 px-3 py-2">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <span className="flex items-center gap-2 font-bold">
          <UtensilsCrossed size={18} className="text-[#FF5722]" />
          <span>Twiggy <span className="text-[#FB923C]">Genie</span></span>
        </span>
        <div className="order-3 flex w-full min-w-0 gap-1.5 overflow-x-auto md:order-none md:w-auto md:flex-1">
          <Pill icon={<MapPin size={12} />} tone="border-slate-700 text-slate-200">{profile.city}</Pill>
          <Pill icon={<Leaf size={12} />} tone="border-emerald-500/40 bg-emerald-500/10 text-emerald-300">{dietLabel(profile.diet)}</Pill>
          {profile.allergens.map((a) => (
            <Pill key={a} icon={<Ban size={12} />} tone="border-rose-500/40 bg-rose-500/10 text-rose-300">
              <span className="capitalize">{allergenLabel(a)}</span>
            </Pill>
          ))}
          <Pill icon={<Wallet size={12} />} tone="border-amber-500/40 bg-amber-500/10 text-amber-300">{rupees(profile.default_budget)}</Pill>
          {context?.weather && (
            <Pill icon={<CloudSun size={12} />} tone="border-sky-500/40 bg-sky-500/10 text-sky-200">
              {Math.round(context.weather.temperature_c)}°C {context.weather.condition} · {context.meal_period}
            </Pill>
          )}
        </div>
        <nav className="ml-auto flex items-center gap-0.5">
          <Action icon={<User size={16} />} label="Profile" onClick={p.onProfile} disabled={p.busy} />
          <Action icon={<Users size={16} />} label="Group Order" onClick={p.onGroup} />
          <Action icon={<Plug size={16} />} label="Connect MCP" onClick={p.onMcp} />
          <Action icon={<Plus size={16} />} label="New Chat" onClick={p.onNewChat} disabled={p.busy} />
          <Action icon={<LogOut size={16} />} label={profile.is_eval_user ? "Switch Profile" : "Sign Out"} onClick={p.onSignOut} />
          <button onClick={p.onPanel} aria-label="Cart and orders" className="relative rounded-lg p-2 text-slate-300 lg:hidden">
            <ShoppingCart size={18} />
            {p.cartCount > 0 && (
              <span className="absolute -top-0.5 -right-0.5 rounded-full bg-[#FF5722] px-1 text-[10px] text-white">{p.cartCount}</span>
            )}
          </button>
        </nav>
      </div>
    </header>
  );
}
