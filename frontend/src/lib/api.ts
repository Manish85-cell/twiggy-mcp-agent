export const API = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

export interface Item { dish_id: string; name: string; quantity: number; line_total: number }
export interface Cart {
  restaurant: { name: string } | null; items: Item[]; total_amount: number;
  eta_minutes: number | null; delivery_address: string; default_budget: number;
  exceeds_budget: boolean; requires_high_value_reconfirmation: boolean;
}
export interface Trace { tool: string; args: unknown; ok?: boolean; ms?: number; code?: string; summary?: string }
export interface Msg { role: "user" | "assistant"; text: string; tools: Trace[]; preview?: Cart }
export interface Context { chips: (string | { label?: string; text?: string; prompt?: string })[];
  city: string; meal_period: string; weather: { temperature_c: number } | null }

export async function api<T>(path: string, token?: string, method = "GET", body?: unknown): Promise<T> {
  const res = await fetch(API + path, {
    method,
    headers: { "Content-Type": "application/json", ...(token ? { Authorization: `Bearer ${token}` } : {}) },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!res.ok) {
    const e: { detail?: string | { message?: string } } = await res.json().catch(() => ({}));
    const d = e.detail;
    throw new Error((typeof d === "string" ? d : d?.message) ?? `Request failed (${res.status})`);
  }
  return res.json() as Promise<T>;
}

export async function sse(res: Response, on: (event: string, data: Record<string, unknown>) => void) {
  if (!res.ok || !res.body) {
    const e: { detail?: { message?: string } } = await res.json().catch(() => ({}));
    throw new Error(e.detail?.message ?? `Stream failed (${res.status})`);
  }
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "", event = "message", data: string[] = [];
  for (;;) {
    const { done, value } = await reader.read();
    if (done) return;
    buffer += decoder.decode(value, { stream: true });
    const lines = buffer.split(/\r?\n/);
    buffer = lines.pop() ?? "";
    for (const line of lines) {
      if (line.startsWith("event:")) event = line.slice(6).trim();
      else if (line.startsWith("data:")) data.push(line.slice(5).trim());
      else if (line === "") {
        if (data.length) {
          let parsed: Record<string, unknown> | null = null;
          try { parsed = JSON.parse(data.join("\n")); } catch { /* ignore non-JSON keepalives */ }
          if (parsed) on(event, parsed);
        }
        event = "message"; data = [];
      }
    }
  }
}
