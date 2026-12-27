export const API = (process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000").replace(/\/+$/, "");

/* eslint-disable @typescript-eslint/no-explicit-any */
export type Any = any;

export type Diet = "veg" | "jain" | "eggetarian" | "nonveg";
export const CITIES = ["Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune"];
export const DIETS: { value: Diet; label: string }[] = [
  { value: "veg", label: "Veg" },
  { value: "jain", label: "Jain" },
  { value: "eggetarian", label: "Eggetarian" },
  { value: "nonveg", label: "Non-veg" },
];
export const ALLERGENS = ["peanut", "tree_nut", "dairy", "gluten", "soy", "egg", "shellfish"];

export const dietLabel = (diet: string) => DIETS.find((d) => d.value === diet)?.label ?? diet;
export const allergenLabel = (value: string) => value.replace(/_/g, " ");
export const rupees = (value: number) => `₹${(value ?? 0).toLocaleString("en-IN")}`;

export interface Profile {
  id: string;
  email: string;
  name: string;
  city: string;
  address: string;
  diet: Diet;
  allergens: string[];
  default_budget: number;
  is_eval_user: boolean;
}

export interface CartLine {
  dish_id: string;
  name: string;
  unit_price: number;
  quantity: number;
  line_total: number;
  added_by?: string | null;
}

export interface Cart {
  restaurant: { id: string; name: string } | null;
  items: CartLine[];
  item_count: number;
  total_amount: number;
  eta_minutes?: number | null;
  delivery_address?: string;
}

export interface CheckoutPreview extends Cart {
  confirmation_id: string;
  expires_at: string;
  subtotal: number;
  delivery_fee: number;
  taxes: number;
  eta_minutes: number;
  delivery_address: string;
  default_budget: number;
  exceeds_budget: boolean;
  requires_high_value_reconfirmation: boolean;
  warning_message: string | null;
}

export interface Order {
  id: string;
  status: string;
  status_message?: string;
  restaurant: { id?: string; name: string };
  items: CartLine[];
  total_amount: number;
  eta_minutes: number;
  delivery_address: string;
  created_at?: string;
}

export interface ChatContext {
  weather: { temperature_c: number; condition: string; suggestion: string } | null;
  meal_period: string;
  local_time: string;
  usual_summary: string;
  has_past_orders: boolean;
  preferences?: { favorite_restaurants?: { name: string }[] };
  chips: string[];
}

export class ApiError extends Error {
  constructor(message: string, public status: number, public code?: string) {
    super(message);
  }
}

function errorMessage(data: Any, status: number): string {
  const detail = data?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail))
    return detail
      .map((d) => `${d.loc?.[d.loc.length - 1] ?? "input"}: ${String(d.msg).replace("Value error, ", "")}`)
      .join(". ");
  return detail?.message || `Request failed (${status})`;
}

export async function api<T = Any>(path: string, token?: string, method = "GET", body?: unknown): Promise<T> {
  const headers: Record<string, string> = {};
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (token) headers.Authorization = `Bearer ${token}`;
  let res: Response;
  try {
    res = await fetch(`${API}${path}`, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      cache: "no-store",
    });
  } catch {
    throw new ApiError("Cannot reach the server. It may be waking up, so please retry in a moment.", 0);
  }
  const data = await res.json().catch(() => null);
  if (!res.ok) throw new ApiError(errorMessage(data, res.status), res.status, data?.error_code);
  return data as T;
}

export interface RestaurantInfo {
  id: string;
  name: string;
  city: string;
  cuisine: string;
  about: string;
  rating: number;
  open_hours: string;
  is_open: boolean;
  price_band: number;
}

export interface Dish {
  id: string;
  name: string;
  price: number;
  veg_type: "veg" | "egg" | "nonveg";
  jain_friendly: boolean;
  spice_level: number;
  allergens: string[];
  prep_minutes: number;
  eta_minutes: number;
  rating: number;
}

export interface MenuDish extends Dish {
  is_safe_for_user: boolean;
  safety_warnings: string[];
}

export interface RestaurantHit extends RestaurantInfo {
  distance_km: number;
  eta_minutes: number;
  matching_dishes: Dish[];
}

export interface Menu {
  restaurant: RestaurantInfo;
  distance_km: number;
  travel_minutes: number;
  dishes: MenuDish[];
}

type Params = Record<string, string | number | boolean | undefined>;

function queryString(params: Params): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params))
    if (value !== undefined && value !== "") search.set(key, String(value));
  const text = search.toString();
  return text ? `?${text}` : "";
}

export const listRestaurants = (
  token: string,
  params: { query?: string; cuisine?: string; include_closed?: boolean; limit?: number } = {},
) => api<RestaurantHit[]>(`/api/restaurants${queryString(params)}`, token);

export const getRestaurantMenu = (
  token: string,
  restaurantId: string,
  params: { safe_only?: boolean; query?: string } = {},
) => api<Menu>(`/api/restaurants/${encodeURIComponent(restaurantId)}/menu${queryString(params)}`, token);

export const addCartItemDirect = (token: string, dishId: string, quantity: number, replaceCart = false) =>
  api<Cart>("/api/cart/items", token, "POST", { dish_id: dishId, quantity, replace_cart: replaceCart });

/** Direct checkout: same server guardrails as Genie, no model call. */
export const previewOrderDirect = (token: string) =>
  api<CheckoutPreview>("/api/orders/preview", token, "POST");

export const placeOrderDirect = (token: string, confirmationId: string, confirmHighValue: boolean) =>
  api<Order>("/api/orders", token, "POST", {
    confirmation_id: confirmationId,
    confirm_high_value: confirmHighValue,
  });

/** POST with a server-sent-events response (EventSource only supports GET). */
export async function sse(
  path: string,
  token: string,
  body: unknown,
  onEvent: (event: string, data: Any) => void,
  signal?: AbortSignal,
): Promise<void> {
  const res = await fetch(`${API}${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
    body: JSON.stringify(body),
    signal,
  });
  if (!res.ok || !res.body) {
    const data = await res.json().catch(() => null);
    throw new ApiError(errorMessage(data, res.status), res.status);
  }
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { done, value } = await reader.read();
    buffer += decoder.decode(value, { stream: !done }).replace(/\r/g, "");
    let end: number;
    while ((end = buffer.indexOf("\n\n")) >= 0) {
      const block = buffer.slice(0, end);
      buffer = buffer.slice(end + 2);
      let event = "message";
      let data = "";
      for (const line of block.split("\n")) {
        if (line.startsWith("event:")) event = line.slice(6).trim();
        else if (line.startsWith("data:")) data += line.slice(5).trim();
      }
      if (data) onEvent(event, JSON.parse(data));
    }
    if (done) return;
  }
}
