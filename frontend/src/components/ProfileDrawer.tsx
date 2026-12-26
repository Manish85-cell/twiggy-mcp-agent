"use client";

import { FormEvent, useState } from "react";
import { Profile, api } from "@/lib/api";
import ProfileFields, { ProfileForm } from "./ProfileFields";
import { Dialog, primaryButton } from "./ui";

export default function ProfileDrawer({
  token,
  profile,
  onClose,
  onSaved,
}: {
  token: string;
  profile: Profile;
  onClose: () => void;
  onSaved: (profile: Profile) => void;
}) {
  const [form, setForm] = useState<ProfileForm>({
    city: profile.city,
    address: profile.address,
    diet: profile.diet,
    allergens: profile.allergens,
    budget: String(profile.default_budget),
  });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const saved = await api<Profile>("/api/profile", token, "PUT", {
        city: form.city,
        diet: form.diet,
        allergens: form.allergens,
        default_budget: Number(form.budget),
        ...(form.address.trim() ? { address: form.address.trim() } : {}),
      });
      onSaved(saved);
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  }

  return (
    <Dialog title="Profile settings" onClose={onClose} drawer>
      <form onSubmit={submit} className="space-y-4">
        <p className="text-sm text-slate-400">
          Changes apply to your next search, cart and order. A cart that breaks a new rule is blocked at preview.
        </p>
        <ProfileFields value={form} onChange={setForm} />
        {error && <p role="alert" className="text-sm text-rose-300">{error}</p>}
        <button className={`${primaryButton} w-full`} disabled={busy}>
          {busy ? "Saving…" : "Save changes"}
        </button>
      </form>
    </Dialog>
  );
}
