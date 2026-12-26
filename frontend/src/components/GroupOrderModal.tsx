"use client";

import { ExternalLink, LoaderCircle } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { CopyButton, Dialog, ghostButton, inputClass } from "./ui";

export default function GroupOrderModal({
  token,
  onClose,
  onActive,
}: {
  token: string;
  onClose: () => void;
  onActive: (code: string | null) => void;
}) {
  const [code, setCode] = useState("");
  const [error, setError] = useState("");
  const [closed, setClosed] = useState(false);

  useEffect(() => {
    let alive = true;
    // Returns the existing active link or creates one.
    api<{ share_code: string }>("/api/group-cart", token, "POST")
      .then((data) => {
        if (!alive) return;
        setCode(data.share_code);
        onActive(data.share_code);
      })
      .catch((e: Error) => alive && setError(e.message));
    return () => {
      alive = false;
    };
  }, [token, onActive]);

  // Built from this site's address, so it works whatever FRONTEND_URL says.
  const link = code && typeof window !== "undefined" ? `${window.location.origin}/group/${code}` : "";

  async function close() {
    setError("");
    try {
      await api(`/api/group-cart/${code}`, token, "DELETE");
      setClosed(true);
      onActive(null);
    } catch (e) {
      setError((e as Error).message);
    }
  }

  return (
    <Dialog title="Group order" onClose={onClose}>
      {error && <p role="alert" className="mb-3 text-sm text-rose-300">{error}</p>}
      {closed ? (
        <p className="text-sm text-slate-300">The link is closed. Open Group Order again to create a new one.</p>
      ) : !link ? (
        !error && <LoaderCircle className="mx-auto animate-spin text-orange-400" />
      ) : (
        <div className="space-y-3">
          <p className="text-sm text-slate-400">
            Friends add dishes to your cart from this link. Your diet and allergy rules apply to what they add. Anyone
            with the link can see your first name, city, diet, allergens and cart.
          </p>
          <input readOnly className={inputClass} value={link} onFocus={(e) => e.target.select()} aria-label="Group link" />
          <div className="flex flex-wrap gap-2">
            <CopyButton text={link} label="Copy link" />
            <a className={ghostButton} href={link} target="_blank" rel="noreferrer">
              <ExternalLink size={14} /> Open in new tab
            </a>
            <button onClick={close} className={`${ghostButton} ml-auto text-rose-300`}>
              Close Group Link
            </button>
          </div>
        </div>
      )}
    </Dialog>
  );
}
