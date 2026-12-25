"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { API, api, sse, type Cart, type Context, type Msg, type Trace } from "@/lib/api";
import ToolTrace from "@/components/ToolTrace";
import CartPanel from "@/components/CartPanel";

const DEMOS = [
  { label: "Bengaluru · Veg · No peanuts (₹300)", city: "Bengaluru", diet: "veg", allergens: ["peanut"], budget: 300 },
  { label: "Mumbai · Jain (₹500)", city: "Mumbai", diet: "jain", allergens: [], budget: 500 },
  { label: "Chennai · Non-veg · No shellfish (₹500)", city: "Chennai", diet: "nonveg", allergens: ["shellfish"], budget: 500 },
  { label: "Hyderabad · Veg · Office bulk test (₹400)", city: "Hyderabad", diet: "veg", allergens: [], budget: 400 },
];
interface Session { token: string; label: string; id: string }

export default function Page() {
  const [s, setS] = useState<Session | null>(null);
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [cart, setCart] = useState<Cart | null>(null);
  const [ctx, setCtx] = useState<Context | null>(null);
  const [orders, setOrders] = useState<Record<string, string>>({});
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [drawer, setDrawer] = useState(false);
  const streams = useRef<AbortController[]>([]);
  const inputRef = useRef<HTMLInputElement>(null);
  const fail = (e: unknown) => setError(e instanceof Error ? e.message : "Something went wrong");

  useEffect(() => {
    try { const v = localStorage.getItem("genie"); if (v) setS(JSON.parse(v) as Session); } catch { /* storage unavailable */ }
    const list = streams.current;
    return () => list.forEach((c) => c.abort());
  }, []);

  const refresh = useCallback(async (token: string) => setCart(await api<Cart>("/api/cart", token)), []);
  useEffect(() => {
    if (!s) return;
    refresh(s.token).catch(fail);
    api<Context>("/api/context", s.token).then(setCtx).catch(fail);
  }, [s, refresh]);

  async function start(d: (typeof DEMOS)[number]) {
    setError(""); setBusy(true);
    try {
      const { label, ...body } = d;
      const r = await api<{ token: string }>("/api/eval/token", undefined, "POST", body);
      const next = { token: r.token, label, id: Date.now().toString(36) };
      try { localStorage.setItem("genie", JSON.stringify(next)); } catch { /* storage unavailable */ }
      setS(next);
    } catch (e) { fail(e); } finally { setBusy(false); }
  }

  function leave() {
    streams.current.splice(0).forEach((c) => c.abort());
    try { localStorage.removeItem("genie"); } catch { /* storage unavailable */ }
    setS(null); setMsgs([]); setCart(null); setCtx(null); setOrders({}); setError("");
  }

  function track(id: string, token: string) {
    const c = new AbortController(); streams.current.push(c);
    // fetch rather than EventSource, so named and unnamed events are both received
    fetch(`${API}/api/orders/${id}/events?token=${encodeURIComponent(token)}`, { signal: c.signal })
      .then((r) => sse(r, (_, d) => { if (typeof d.status === "string") setOrders((o) => ({ ...o, [id]: String(d.status) })); }))
      .catch((e) => { if (!c.signal.aborted) fail(e); });
  }

  const patch = (f: (m: Msg) => Msg) => setMsgs((all) => all.map((m, i) => (i === all.length - 1 ? f(m) : m)));

  async function send(message: string) {
    if (!s || busy || !message.trim()) return;
    setBusy(true); setError(""); setInput("");
    setMsgs((m) => [...m, { role: "user", text: message, tools: [] }, { role: "assistant", text: "", tools: [] }]);
    try {
      const res = await fetch(`${API}/api/chat/stream`, {
        method: "POST",
        headers: { "Content-Type": "application/json", Authorization: `Bearer ${s.token}` },
        body: JSON.stringify({ message, session_id: s.id }),
      });
      await sse(res, (event, d) => {
        if (event === "tool_start") patch((m) => ({ ...m, tools: [...m.tools, { tool: String(d.tool), args: d.args }] }));
        if (event === "tool_result") {
          const done: Partial<Trace> = { ok: Boolean(d.ok), ms: Number(d.duration_ms), summary: String(d.summary ?? ""), code: d.error_code as string | undefined };
          const raw = d.result as (Cart & { preview?: Cart }) | undefined;
          const p = d.tool === "preview_order" && d.ok ? raw?.preview ?? raw : undefined;
          patch((m) => {
            const at = m.tools.findIndex((t) => t.tool === d.tool && t.ok === undefined);
            return { ...m, tools: m.tools.map((t, i) => (i === at ? { ...t, ...done } : t)), preview: p && Array.isArray(p.items) ? p : m.preview };
          });
        }
        if (event === "token") patch((m) => ({ ...m, text: m.text + String(d.text) }));
        if (event === "cart_update") setCart(d as unknown as Cart);
        if (event === "order_placed") {
          const id = String(d.order_id);
          setOrders((o) => ({ ...o, [id]: String(d.status) })); track(id, s.token);
        }
        if (event === "error") setError(String(d.message));
      });
      await refresh(s.token);
    } catch (e) { fail(e); } finally { setBusy(false); }
  }

  async function mutate(path: string, method: string, body?: unknown) {
    if (!s) return;
    setBusy(true); setError("");
    try { await api(path, s.token, method, body); await refresh(s.token); } catch (e) { fail(e); } finally { setBusy(false); }
  }

  if (!s) return (
    <main className="mx-auto max-w-md space-y-3 p-6">
      <h1 className="text-3xl font-bold">Twiggy Genie</h1>
      <p className="text-slate-400">Pick a demo profile to start ordering.</p>
      {DEMOS.map((d) => <button key={d.label} disabled={busy} onClick={() => start(d)} className="block w-full rounded border border-slate-700 p-3 text-left hover:border-[#FB923C] disabled:opacity-50">{d.label}</button>)}
      {error && <p role="alert" className="text-rose-400">{error}</p>}
    </main>
  );

  return (
    <div className="flex h-dvh flex-col">
      <header className="flex flex-wrap items-center gap-3 border-b border-slate-700 p-3 text-sm">
        <strong className="text-lg text-[#FB923C]">Twiggy Genie</strong>
        <span className="rounded-full border border-emerald-700 px-3">{s.label}</span>
        {ctx && <span>{ctx.city}{ctx.weather && `, ${Math.round(ctx.weather.temperature_c)}°C`}, {ctx.meal_period}</span>}
        <button disabled={busy} className="ml-auto" onClick={() => { setMsgs([]); setS({ ...s, id: Date.now().toString(36) }); }}>New chat</button>
        <button disabled={busy} onClick={leave}>Switch profile</button>
        <button className="md:hidden" onClick={() => setDrawer(!drawer)}>Cart ({cart?.items.length ?? 0})</button>
      </header>
      <div className="flex min-h-0 flex-1">
        <main className="flex min-w-0 flex-1 flex-col">
          <div className="flex-1 space-y-4 overflow-y-auto p-4" aria-live="polite">
            {!msgs.length && <div className="flex flex-wrap gap-2">{ctx?.chips.map((c) => {
              const text = typeof c === "string" ? c : c.prompt ?? c.text ?? c.label ?? "";
              return <button key={text} onClick={() => send(text)} className="rounded-full border border-slate-600 px-3 py-1">{text}</button>;
            })}</div>}
            {msgs.map((m, n) => (
              <div key={n} className={m.role === "user" ? "ml-auto w-fit max-w-[85%] rounded-lg bg-slate-700 p-3" : "max-w-[85%]"}>
                {m.tools.map((t, i) => <ToolTrace key={i} t={t} />)}
                <p className="whitespace-pre-wrap">{m.text.replaceAll("**", "") || (busy && n === msgs.length - 1 ? "Working…" : "")}</p>
                {m.preview && (
                  <section className="mt-2 rounded-lg border border-[#FF5722] p-3 text-sm">
                    <h3 className="font-semibold">{m.preview.restaurant?.name}</h3>
                    {m.preview.items.map((i) => <p key={i.dish_id}>{i.quantity} × {i.name}: ₹{i.line_total}</p>)}
                    <p>Total ₹{m.preview.total_amount}, about {m.preview.eta_minutes} min to {m.preview.delivery_address}</p>
                    {m.preview.requires_high_value_reconfirmation && <p role="alert" className="text-rose-400">High-value order over ₹2,000. Check it before confirming.</p>}
                    {n === msgs.length - 1 && <div className="mt-2 flex gap-2">
                      <button disabled={busy} onClick={() => send("yes")} className="rounded bg-[#FF5722] px-3 py-1 text-white">Yes, place order</button>
                      <button onClick={() => inputRef.current?.focus()} className="px-3">Edit order</button>
                    </div>}
                  </section>
                )}
              </div>
            ))}
            {Object.entries(orders).map(([id, status]) => (
              <div key={id} className="rounded border border-slate-700 p-3 text-sm">
                <p>Order {id}: <strong className="text-[#FB923C]">{status.replaceAll("_", " ")}</strong></p>
                {(status === "PLACED" || status === "ACCEPTED") && <button disabled={busy} className="text-rose-400" onClick={() => mutate(`/api/orders/${id}/cancel`, "POST")}>Cancel order</button>}
              </div>
            ))}
          </div>
          {error && <p role="alert" className="px-4 text-rose-400">{error}</p>}
          <form className="flex gap-2 p-3" onSubmit={(e) => { e.preventDefault(); void send(input); }}>
            <input ref={inputRef} value={input} onChange={(e) => setInput(e.target.value)} aria-label="Message Genie" placeholder="Kuch spicy veg under ₹300" className="min-w-0 flex-1 rounded border border-slate-600 bg-slate-800 p-2" />
            <button disabled={busy} className="rounded bg-[#FF5722] px-4 text-white disabled:opacity-50">Send</button>
          </form>
        </main>
        <aside className={`${drawer ? "fixed inset-y-0 right-0 w-80 bg-slate-900" : "hidden"} overflow-y-auto border-l border-slate-700 p-4 md:static md:block md:w-80`}>
          <button className="mb-3 md:hidden" onClick={() => setDrawer(false)}>Close</button>
          <CartPanel cart={cart} busy={busy} clear={() => mutate("/api/cart", "DELETE")}
            setQty={(id, q) => mutate(`/api/cart/items/${id}`, "PATCH", { quantity: q })}
            checkout={() => { setDrawer(false); void send("Preview my order"); }} />
        </aside>
      </div>
    </div>
  );
}
