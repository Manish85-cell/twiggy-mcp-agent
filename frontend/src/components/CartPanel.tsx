import type { Cart } from "@/lib/api";
interface Props { cart: Cart | null; busy: boolean; setQty: (id: string, q: number) => void; clear: () => void; checkout: () => void }
export default function CartPanel({ cart, busy, setQty, clear, checkout }: Props) {
  if (!cart?.items.length) return <p className="text-slate-400">Your cart is empty. Ask Genie for a dish.</p>;
  return (
    <div className="space-y-3">
      <h2 className="font-semibold">{cart.restaurant?.name}</h2>
      {cart.items.map((i) => (
        <div key={i.dish_id} className="flex items-center gap-2 text-sm">
          <span className="flex-1">{i.name}</span>
          <button disabled={busy} aria-label={`Remove one ${i.name}`} className="px-2" onClick={() => setQty(i.dish_id, i.quantity - 1)}>−</button>
          {i.quantity}
          <button disabled={busy} aria-label={`Add one ${i.name}`} className="px-2" onClick={() => setQty(i.dish_id, i.quantity + 1)}>+</button>
          <span>₹{i.line_total}</span>
        </div>
      ))}
      <p className="font-semibold">Total ₹{cart.total_amount}</p>
      <meter className="w-full" min={0} max={cart.default_budget} value={Math.min(cart.total_amount, cart.default_budget)} />
      <p className={cart.exceeds_budget ? "text-amber-400 text-sm" : "text-sm text-slate-400"}>Budget ₹{cart.default_budget}{cart.exceeds_budget && " exceeded"}</p>
      {cart.requires_high_value_reconfirmation && <p role="alert" className="text-rose-400">Over ₹2,000: needs a second confirmation.</p>}
      <button disabled={busy} onClick={checkout} className="w-full rounded bg-[#FF5722] py-2 font-semibold text-white disabled:opacity-50">Preview and checkout</button>
      <button disabled={busy} onClick={clear} className="w-full text-sm text-slate-400">Clear cart</button>
    </div>
  );
}
