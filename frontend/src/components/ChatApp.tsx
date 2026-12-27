"use client";

import { AlertTriangle, LoaderCircle, Zap } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  API, Any, ApiError, Cart, ChatContext, CheckoutPreview, Order, Profile,
  addCartItemDirect, api, dietLabel, placeOrderDirect, previewOrderDirect, rupees, sse,
} from "@/lib/api";
import { useSpeechOutput } from "@/lib/speech";
import { load, save } from "@/lib/storage";
import BrowseMenu from "./BrowseMenu";
import Composer from "./Composer";
import GroupOrderModal from "./GroupOrderModal";
import McpModal from "./McpModal";
import OrderCard, { isActive } from "./OrderCard";
import ProfileDrawer from "./ProfileDrawer";
import Sidebar, { Tab } from "./Sidebar";
import ToolTrace, { Trace } from "./ToolTrace";
import TopBar from "./TopBar";
import WelcomeHero from "./WelcomeHero";
import { primaryButton } from "./ui";

interface Message {
  role: "user" | "assistant";
  text: string;
  tools: Trace[];
  preview?: Any;
  orderId?: string;
  metrics?: Any;
}

const newId = () => `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 8)}`;

/** Changes when the items or address differ, which makes an earlier preview stale. */
function signature(cart: Any): string {
  const totals = new Map<string, number>();
  for (const i of cart?.items ?? []) totals.set(i.dish_id, (totals.get(i.dish_id) ?? 0) + i.quantity);
  return JSON.stringify([cart?.delivery_address, cart?.total_amount, [...totals].sort()]);
}

export default function ChatApp({ token, onSignOut }: { token: string; onSignOut: (notice?: string) => void }) {
  const [profile, setProfile] = useState<Profile | null>(null);
  const [context, setContext] = useState<ChatContext | null>(null);
  const [cart, setCart] = useState<Cart | null>(null);
  const [orders, setOrders] = useState<Order[]>([]);
  const [messages, setMessages] = useState<Message[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [modal, setModal] = useState<"profile" | "group" | "mcp" | null>(null);
  const [panel, setPanel] = useState(false);
  const [tab, setTab] = useState<Tab>("cart");
  const [groupCode, setGroupCode] = useState<string | null>(null);
  const [checkout, setCheckout] = useState<CheckoutPreview | null>(null);
  const [notice, setNotice] = useState<{ ok: boolean; text: string } | null>(null);
  const tts = useSpeechOutput();
  const [view, setView] = useState<"chat" | "browse">("chat");
  const [browsed, setBrowsed] = useState(false); // mount the menu on first visit, then keep it

  const session = useRef("");
  const inFlight = useRef(false);
  const chatAbort = useRef<AbortController | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const endRef = useRef<HTMLDivElement>(null);

  const fail = useCallback(
    (e: unknown) => {
      if (e instanceof ApiError && e.status === 401) onSignOut("Your session expired. Please sign in again.");
      else setError(e instanceof Error ? e.message : "Something went wrong");
    },
    [onSignOut],
  );

  const refreshCart = useCallback(async () => setCart(await api<Cart>("/api/cart", token)), [token]);
  const refreshOrders = useCallback(async () => setOrders(await api<Order[]>("/api/orders", token)), [token]);
  const refreshContext = useCallback(async () => setContext(await api<ChatContext>("/api/context", token)), [token]);

  const onGroup = useCallback(
    (code: string | null) => {
      setGroupCode(code);
      save("genie.group", code ? { code, token } : null);
    },
    [token],
  );

  useEffect(() => {
    session.current = newId();
    const group = load<{ code: string; token: string }>("genie.group");
    if (group?.token === token) setGroupCode(group.code);
    api<Profile>("/api/profile", token).then(setProfile).catch(fail);
    refreshCart().catch(fail);
    refreshOrders().catch(fail);
    refreshContext().catch(fail);
    return () => chatAbort.current?.abort();
  }, [token, fail, refreshCart, refreshOrders, refreshContext]);

  // Friends add items from another browser, so poll while a group link is open.
  useEffect(() => {
    if (!groupCode) return;
    const timer = setInterval(() => refreshCart().catch(() => undefined), 5000);
    return () => clearInterval(timer);
  }, [groupCode, refreshCart]);

  // Live tracking. Browsers allow few HTTP/1.1 connections per host, so follow the newest two.
  const activeIds = orders.filter((o) => isActive(o.status)).slice(0, 2).map((o) => o.id).join(",");
  useEffect(() => {
    if (!activeIds || typeof window === "undefined" || !("EventSource" in window)) return;
    const sources = activeIds.split(",").map((id) => {
      const source = new EventSource(`${API}/api/orders/${id}/events?token=${encodeURIComponent(token)}`);
      source.onmessage = (e) => {
        const update = JSON.parse(e.data);
        setOrders((all) => all.map((o) => (o.id === id ? { ...o, status: update.status } : o)));
        if (!isActive(update.status)) source.close();
      };
      return source;
    });
    return () => sources.forEach((s) => s.close());
  }, [activeIds, token]);

  // Drop a sidebar preview as soon as the cart it priced changes (edits, chat or friends).
  useEffect(() => {
    if (checkout && cart && signature(cart) !== signature(checkout)) {
      setCheckout(null);
      setNotice({ ok: false, text: "The cart changed, so the preview was cleared. Preview again." });
    }
  }, [cart, checkout]);

  useEffect(() => {
    if (messages.length) endRef.current?.scrollIntoView({ block: "end" });
  }, [messages]);

  const patchLast = (change: (m: Message) => Message) =>
    setMessages((all) => all.map((m, i) => (i === all.length - 1 ? change(m) : m)));

  async function send(text: string) {
    const message = text.trim();
    if (!message || inFlight.current) return;
    inFlight.current = true;
    setBusy(true);
    setError("");
    setNotice(null);
    setInput("");
    tts.cancel();
    setMessages((all) => [...all, { role: "user", text: message, tools: [] }, { role: "assistant", text: "", tools: [] }]);
    const controller = new AbortController();
    chatAbort.current = controller;
    let reply = "";

    try {
      await sse(
        "/api/chat/stream",
        token,
        { message, session_id: session.current },
        (event, data) => {
          if (event === "tool_start") {
            patchLast((m) => ({ ...m, tools: [...m.tools, { tool: data.tool, args: data.args }] }));
          } else if (event === "tool_result") {
            const preview = data.tool === "preview_order" && data.ok ? data.result : undefined;
            patchLast((m) => {
              const at = m.tools.findIndex((t) => t.tool === data.tool && t.ok === undefined);
              const done = { ok: data.ok, ms: data.duration_ms, summary: data.summary, code: data.error_code };
              const tools =
                at >= 0
                  ? m.tools.map((t, i) => (i === at ? { ...t, ...done } : t))
                  : [...m.tools, { tool: data.tool, args: {}, ...done }];
              return { ...m, tools, preview: preview ?? m.preview };
            });
          } else if (event === "token") {
            reply += data.text;
            patchLast((m) => ({ ...m, text: m.text + data.text }));
          } else if (event === "cart_update") {
            setCart(data);
          } else if (event === "order_placed") {
            patchLast((m) => ({ ...m, orderId: data.order_id, preview: undefined }));
            setTab("orders");
            onGroup(null); // the server closes the group link when an order is placed
            refreshOrders().catch(fail);
          } else if (event === "done") {
            patchLast((m) => ({ ...m, metrics: data.metrics }));
            tts.speak(reply);
          } else if (event === "error") {
            setError(data.message);
          }
        },
        controller.signal,
      );
      await Promise.all([refreshCart(), refreshOrders(), refreshContext()]);
    } catch (e) {
      if (!controller.signal.aborted) fail(e);
    } finally {
      inFlight.current = false;
      setBusy(false);
    }
  }

  async function act(work: () => Promise<unknown>) {
    setBusy(true);
    setError("");
    try {
      await work();
    } catch (e) {
      fail(e);
    } finally {
      setBusy(false);
    }
  }

  function dropCheckout() {
    setCheckout(null);
    setNotice(null);
  }
  const setQty = (id: string, quantity: number) => {
    dropCheckout();
    void act(async () => setCart(await api<Cart>(`/api/cart/items/${id}`, token, "PATCH", { quantity })));
  };
  const clearCart = () => {
    dropCheckout();
    void act(async () => setCart(await api<Cart>("/api/cart", token, "DELETE")));
  };

  /** Direct checkout calls share the chat's in-flight lock, so they never overlap. */
  async function direct(work: () => Promise<void>) {
    if (inFlight.current) return;
    inFlight.current = true;
    setBusy(true);
    setError("");
    setNotice(null);
    try {
      await work();
    } catch (e) {
      const failure = e as ApiError;
      if (failure.status === 401) return fail(failure);
      if (failure.status === 0) {
        // The request may have reached the server. Retrying the same id cannot order twice.
        setNotice({ ok: false, text: "Connection lost. Check the Orders tab before trying again." });
      } else {
        setCheckout(null);
        setNotice({ ok: false, text: `${failure.message}${failure.code ? ` (${failure.code})` : ""}` });
      }
      Promise.all([refreshCart(), refreshOrders()]).catch(() => undefined);
    } finally {
      inFlight.current = false;
      setBusy(false);
    }
  }

  const previewDirect = () =>
    direct(async () => {
      const preview = await previewOrderDirect(token);
      setCart(preview); // the preview carries the server's current cart
      setCheckout(preview);
    });

  const confirmDirect = (confirmHighValue: boolean) =>
    direct(async () => {
      if (!checkout) return;
      const order = await placeOrderDirect(token, checkout.confirmation_id, confirmHighValue);
      setCheckout(null);
      onGroup(null); // the server closes the group link when an order is placed
      setOrders((all) => [order, ...all.filter((o) => o.id !== order.id)]); // starts live tracking
      setTab("orders");
      setNotice({ ok: true, text: `Order ${order.id} placed.` });
      Promise.all([refreshCart(), refreshOrders(), refreshContext()]).catch(fail);
    });
  const cancelOrder = (id: string) =>
    act(async () => {
      try {
        await api(`/api/orders/${id}/cancel`, token, "POST");
      } finally {
        await refreshOrders();
      }
    });

  /** Menu "Add": no model call. Returns the server's refusal, if any, for the dish card. */
  async function addDish(dishId: string, quantity: number, replaceCart: boolean): Promise<ApiError | null> {
    if (inFlight.current) return new ApiError("Please wait for the current action to finish.", 409);
    inFlight.current = true;
    setBusy(true);
    try {
      setCart(await addCartItemDirect(token, dishId, quantity, replaceCart));
      dropCheckout();
      return null;
    } catch (e) {
      const problem = e as ApiError;
      if (problem.status === 401) fail(problem);
      // The add may have reached the server, so show what is really in the cart.
      if (problem.status === 0) refreshCart().catch(() => undefined);
      return problem;
    } finally {
      inFlight.current = false;
      setBusy(false);
    }
  }

  function fromPanel(text: string) {
    setView("chat");
    setPanel(false);
    void send(text);
  }

  if (!profile)
    return (
      <div className="flex min-h-dvh flex-col items-center justify-center gap-3">
        {error ? (
          <>
            <p className="max-w-sm px-4 text-center text-rose-300">{error}</p>
            <button className={primaryButton} onClick={() => onSignOut()}>Back to sign in</button>
          </>
        ) : (
          <LoaderCircle className="animate-spin text-orange-400" />
        )}
      </div>
    );

  const cartSignature = signature(cart);
  const placeholder = `Ask Genie for a ${dietLabel(profile.diet)} meal in ${profile.city} under ${rupees(profile.default_budget)}...`;

  return (
    <div className="flex h-dvh flex-col">
      <TopBar
        profile={profile}
        context={context}
        busy={busy}
        cartCount={cart?.item_count ?? 0}
        onProfile={() => setModal("profile")}
        onGroup={() => setModal("group")}
        onMcp={() => setModal("mcp")}
        onNewChat={() => {
          setView("chat");
          session.current = newId();
          setMessages([]);
          setError("");
          tts.cancel();
        }}
        onSignOut={() => onSignOut()}
        onPanel={() => setPanel(true)}
      />
      <div className="flex min-h-0 flex-1">
        <main className="flex min-w-0 flex-1 flex-col">
          <div className="flex justify-center border-b border-slate-800 p-2">
            <div role="tablist" aria-label="Ordering mode" className="grid w-full max-w-xs grid-cols-2 gap-1 rounded-lg bg-slate-900 p-1">
              {(["chat", "browse"] as const).map((v) => (
                <button
                  key={v}
                  role="tab"
                  aria-selected={view === v}
                  onClick={() => {
                    setView(v);
                    if (v === "browse") setBrowsed(true);
                  }}
                  className={`rounded-md py-1.5 text-sm font-medium ${view === v ? "bg-[#FF5722] text-white" : "text-slate-400 hover:text-white"}`}
                >
                  {v === "chat" ? "Genie Chat" : "Browse Menu"}
                </button>
              ))}
            </div>
          </div>
          {browsed && (
            <div className={view === "browse" ? "flex-1 overflow-y-auto px-4" : "hidden"}>
              {/* A new profile changes what is safe, so start again. */}
              <BrowseMenu
                key={`${profile.city}|${profile.diet}|${profile.allergens.join()}`}
                token={token}
                city={profile.city}
                cart={cart}
                busy={busy}
                onAdd={addDish}
                onUnauthorized={fail}
              />
            </div>
          )}
          <div className={view === "chat" ? "flex-1 overflow-y-auto px-4" : "hidden"} aria-live="polite">
            {!messages.length ? (
              <WelcomeHero profile={profile} context={context} onPick={send} busy={busy} />
            ) : (
              <div className="mx-auto max-w-3xl space-y-4 py-4">
                {messages.map((m, n) => {
                  const last = n === messages.length - 1;
                  if (m.role === "user")
                    return (
                      <div key={n} className="ml-auto w-fit max-w-[85%] rounded-2xl rounded-br-sm bg-[#FF5722]/90 px-4 py-2 text-sm text-white">
                        {m.text}
                      </div>
                    );
                  const order = orders.find((o) => o.id === m.orderId);
                  const stale = m.preview && signature(m.preview) !== cartSignature;
                  return (
                    <div key={n} className="max-w-[92%] space-y-2">
                      {m.tools.length > 0 && <div>{m.tools.map((t, i) => <ToolTrace key={i} t={t} />)}</div>}
                      {m.text ? (
                        <p className="text-sm leading-relaxed whitespace-pre-wrap">{m.text.replace(/\*\*/g, "")}</p>
                      ) : (
                        busy && last && (
                          <p className="flex items-center gap-2 text-sm text-slate-400">
                            <LoaderCircle size={14} className="animate-spin" /> Working…
                          </p>
                        )
                      )}
                      {m.preview && (
                        <section className="rounded-xl border border-[#FF5722]/70 bg-orange-500/5 p-4 text-sm">
                          <h3 className="font-semibold">Order preview · {m.preview.restaurant?.name}</h3>
                          <ul className="my-2 space-y-1">
                            {m.preview.items?.map((i: Any, k: number) => (
                              <li key={k} className="flex justify-between gap-3">
                                <span>{i.quantity} × {i.name}</span>
                                <span>{rupees(i.line_total)}</span>
                              </li>
                            ))}
                          </ul>
                          <p className="flex justify-between border-t border-slate-800 pt-2 font-semibold">
                            <span>Total</span>
                            <span>{rupees(m.preview.total_amount)}</span>
                          </p>
                          <p className="mt-1 text-xs text-slate-400">
                            About {m.preview.eta_minutes} min to {m.preview.delivery_address}
                          </p>
                          {m.preview.requires_high_value_reconfirmation && (
                            <p role="alert" className="mt-2 flex gap-2 rounded-lg bg-rose-500/10 p-2 text-xs text-rose-200">
                              <AlertTriangle size={15} className="shrink-0" /> High-value order over ₹2,000. Check it carefully before confirming.
                            </p>
                          )}
                          {last && !busy && !stale && (
                            <div className="mt-3 flex gap-2">
                              <button
                                onClick={() => send(m.preview.requires_high_value_reconfirmation ? "yes, confirm" : "yes")}
                                className={primaryButton}
                              >
                                Yes, Place Order
                              </button>
                              <button onClick={() => inputRef.current?.focus()} className="px-3 text-slate-300">Edit order</button>
                            </div>
                          )}
                          {last && !busy && stale && (cart?.items.length ?? 0) > 0 && (
                            <button onClick={() => send("Preview my order")} className="mt-3 text-xs text-amber-300 underline">
                              The cart changed. Get a new preview.
                            </button>
                          )}
                        </section>
                      )}
                      {order && <OrderCard order={order} onCancel={cancelOrder} busy={busy} />}
                      {m.metrics && m.metrics.input_tokens === 0 && m.metrics.tool_call_count > 0 &&
                        m.tools.every((t) => t.ok) ? (
                        <p className="inline-flex items-center gap-1 rounded-full bg-emerald-500/10 px-2 py-0.5 text-[11px] text-emerald-300">
                          <Zap size={11} /> Instant MCP fast-path · 0 tokens · $0.0000 ·{" "}
                          {(m.metrics.latency_ms / 1000).toFixed(2)} s
                        </p>
                      ) : m.metrics && (
                        <p className="text-[11px] text-slate-500">
                          {m.metrics.tool_call_count} tool calls · {(m.metrics.latency_ms / 1000).toFixed(1)} s ·{" "}
                          {m.metrics.input_tokens + m.metrics.output_tokens} tokens · $
                          {m.metrics.estimated_cost_usd.toFixed(4)} · {m.metrics.model}
                        </p>
                      )}
                    </div>
                  );
                })}
                <div ref={endRef} />
              </div>
            )}
          </div>
          {error && <p role="alert" className="px-4 py-1 text-sm text-rose-300">{error}</p>}
          <div className={view === "chat" ? "" : "hidden"}>
            <Composer value={input} onChange={setInput} onSend={send} busy={busy} placeholder={placeholder} inputRef={inputRef} tts={tts} />
          </div>
        </main>
        <Sidebar
          open={panel}
          onClose={() => setPanel(false)}
          tab={tab}
          setTab={setTab}
          orders={orders}
          favorite={context?.preferences?.favorite_restaurants?.[0]?.name}
          onCancel={cancelOrder}
          onUsual={(name) => fromPanel(`Order my usual from ${name}`)}
          cartProps={{
            cart,
            profile,
            busy,
            groupActive: !!groupCode,
            setQty,
            clear: clearCart,
            checkout: previewDirect,
            preview: checkout,
            confirmOrder: confirmDirect,
            cancelPreview: dropCheckout,
            notice,
            startGroup: () => {
              setPanel(false);
              setModal("group");
            },
          }}
        />
      </div>

      {modal === "profile" && (
        <ProfileDrawer
          token={token}
          profile={profile}
          onClose={() => setModal(null)}
          onSaved={(saved) => {
            setProfile(saved);
            setModal(null);
            Promise.all([refreshContext(), refreshCart()]).catch(fail);
          }}
        />
      )}
      {modal === "group" && <GroupOrderModal token={token} onClose={() => setModal(null)} onActive={onGroup} />}
      {modal === "mcp" && <McpModal token={token} onClose={() => setModal(null)} />}
    </div>
  );
}
