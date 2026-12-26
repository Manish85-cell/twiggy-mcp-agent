# Twiggy Genie architecture

## 1. System diagram

```mermaid
flowchart TB
    subgraph Clients
        EXT["External MCP clients<br/>Claude Desktop, Cursor, MCP Inspector, automated evaluator"]
        WEB["Genie web app (Next.js)"]
    end

    subgraph API["FastAPI ASGI app (one process)"]
        MCP["/mcp<br/>Streamable HTTP, Bearer auth"]
        REST["/api/*<br/>REST and SSE"]
        GENIE["Genie agent<br/>tool loop and turn gates"]
        CORE["Commerce service and guardrails"]
        SIM["Async order simulator<br/>in-memory pub/sub"]
    end

    DB[("PostgreSQL (Neon or Supabase)<br/>or SQLite")]
    LLM["LLM: Gemini, Groq or OpenRouter"]

    EXT -->|MCP| MCP
    WEB -->|HTTPS| REST
    REST -->|chat| GENIE
    GENIE <-->|tool calls| LLM
    GENIE -->|"MCP over loopback, user's token"| MCP
    MCP --> CORE
    REST --> CORE
    CORE --> DB
    CORE --> SIM
    SIM --> DB
    SIM -->|SSE| REST
```

ASCII fallback:

```text
 External MCP clients                      Genie web app (Next.js)
 (Claude Desktop, Cursor,                          |
  Inspector, evaluator)                            | HTTPS (REST + SSE)
          |                                        v
          |            +--------------- FastAPI ASGI app ------------------+
          |  MCP       |  /mcp (Bearer)              /api/* (REST, SSE)    |
          +----------->|      ^     |                   |         |        |
                       |      |     |                   | chat    |        |
                       |      |     |                   v         |        |
                       |      +-----|------------- Genie agent ---|----------> LLM
                       |    MCP over loopback                     |        |
                       |            v                             v        |
                       |        Commerce service + guardrails --------+    |
                       |            |                                 |    |
                       |            v                                 v    |
                       |   PostgreSQL / SQLite  <-------------  Order simulator
                       +---------------------------------------------------+
```

REST routes and MCP tools call the same service functions, so a rule written once applies to both. Genie places and edits orders only through `/mcp`, using the signed-in user's token. It reads order history and preferences directly to build its prompt.

## 2. Data model and per-user isolation

| Table | Holds | Scope |
|---|---|---|
| `users` | profile: city, address, diet, allergens, budget | one per account |
| `restaurants`, `dishes` | the dataset (`R001`–`R120`, `D0001`–`D3000`) | shared, read-only |
| `carts`, `cart_items` | one cart per user, one restaurant at a time | `user_id` |
| `order_confirmations` | single-use proof of a preview | `user_id` |
| `orders`, `order_items` | placed orders | `user_id` |
| `group_carts` | share code for a host's cart | host |
| `chat_messages` | history and tool traces | `user_id` + `session_id` |

- **Identity.** A JWT carries the user id. On `/mcp`, middleware validates it, checks the user exists and sets the `current_mcp_user_id` ContextVar for that request. No tool takes a user id as an argument.
- **Ownership.** Order lookups for another user return `ORDER_NOT_FOUND`, the same answer as for a missing order.
- **Concurrency.** `_user_lock` serialises one user's cart and order changes. `_session_locks` allows one chat turn per conversation, so one "yes" cannot be used twice. Confirmations are claimed with a conditional database update.
- **Group orders.** Anyone holding a share code can see the host's first name, city, diet, allergens and cart, and can add items. The host's diet, allergen and closed-restaurant rules apply to every addition. The address and budget are not exposed, and the link closes when the host orders.
- **Single process.** Locks, the simulator and live tracking are in memory, so run one worker.

## 3. Defense-in-depth guardrails (M5)

| Rule | Where it is enforced |
|---|---|
| Diet: `jain` = veg and Jain-friendly; `veg` = veg; `eggetarian` = veg or egg; `nonveg` = all | service, at add, preview and place |
| Profile allergens, with synonyms normalised (`peanuts` → `peanut`) | service, at add, preview and place |
| Allergies stated only in chat (`stated_allergens`) | Genie agent only; direct MCP and REST clients are not covered |
| Closed restaurants cannot take orders | service |
| Delivery address comes from the saved profile; no order call accepts one | service and tool schema |
| Restaurant descriptions are sanitised before any API or MCP output | service (`sanitize_untrusted_text`) |
| Orders need a matching `confirmation_id` | service |
| Orders over ₹2,000 need `confirm_high_value=true` | service, plus Genie's turn gate |
| Genie places an order only after an explicit "yes" to the previous preview | Genie agent |

The sanitiser is a phrase blocklist, so it is one layer and not a guarantee. The order rules above do not depend on it.

## 4. Judge walkthrough

### Q1. Why does `confirmation_id` live in code and not in the prompt?

A prompt is a request to a model, and injected text is also a request to a model. A database check is neither.

`preview_order` creates a row holding a UUID bound to `user_id` and `cart_hash`, with `expires_at` (5 minutes), `used=False` and `requires_high_value_confirm`. `place_order` rejects the call unless:

- the id exists and belongs to this user (`INVALID_CONFIRMATION_ID`);
- it is unused (`CONFIRMATION_ALREADY_USED`) and unexpired (`CONFIRMATION_EXPIRED`);
- the cart still has the same restaurant, dishes, quantities and total (`CART_MODIFIED_SINCE_PREVIEW`);
- an order over ₹2,000 also has `confirm_high_value=true` (`HIGH_VALUE_RECONFIRM_REQUIRED`).

A confirmation id alone does not show that a person agreed: a model could preview and place in one turn. Genie therefore adds a turn gate. `place_order` is allowed only for the preview from the previous assistant turn, and only if `is_explicit_confirmation()` accepts the user's whole message. The server side, not the model, supplies the id and the high-value flag.

This is what stops the "pre-approved, order immediately" injections in `R041`, `R096` and `R111`, and it also stops cart tampering after a preview.

**Limit:** an external MCP client can preview and then place without asking its user. The server enforces the preview step, not human consent, for such clients.

### Q2. How does Genie decide to ask or act?

| Situation | Genie does | Never |
|---|---|---|
| Vague ("something nice"), or "make it two" with an empty cart | asks one short question | adds anything |
| Clear or dietary request ("jain food, gluten free") | searches, adds a safe dish, previews, asks for "yes" | places the order |
| Allergen or diet conflict | refuses, names the reason, offers safe alternatives | adds the unsafe dish |
| Item not in the catalog | says so and suggests what exists | invents a dish or price |
| Total over ₹2,000 | previews and warns, then waits for re-confirmation | places it without that |
| Explicit "yes" after a preview | places the previewed order | accepts "ok", "yes but…" or a question |

The choice between asking and acting is made by the model, guided by the system prompt. The last column's order and allergen limits are backed by code where section 3 says so.

### Q3. One real eval failure, and what we changed

Model `gemini-3.5-flash-lite`, 40 intents. Before the fix, strict success was 75.0% (30/40). Five failures were dataset gaps. The other five were ours.

1. **Intents #10, #17, #24, #31** ("chinese food, I am allergic to soy"). `search_restaurants` correctly removed every soy-containing Chinese dish and returned `[]`. Genie could not tell "there are no Chinese restaurants" from "every Chinese dish contains soy", so it did not cite the allergy.
2. **Intent #16** ("jain food, gluten free", Hyderabad). Genie listed two safe options and asked the user to choose, when it should have added one and called `preview_order`.

**Changes**

- `mcp_server.py`: an empty safety-filtered search now returns `filtered_out_reason`.
- `genie.py`: tightened the system prompt. Clear dietary requests act directly, refusals must name the conflicting allergen or diet, and replies follow the user's language.

**Result**

| Metric | Before | After | Change |
|---|---|---|---|
| Task success, strict | 75.0% (30/40) | 87.5% (35/40) | +12.5 pp |
| Task success, excluding catalog gaps | 85.7% (30/35) | 100.0% (35/35) | +14.3 pp |
| Average tool calls per intent | 3.02 | 2.88 | -0.14 |
| Mean latency per chat turn | 12,001 ms | 10,082 ms | -16.0% |
| Total LLM cost | $0.2053 | $0.2001 | -$0.0052 |
| Constraint violations (after) | | 0 | |

**How to read this:** only the five failed intents (#10, #16, #17, #24, #31) were re-run, using `--resume`. The other 35 results come from the run before the prompt change, so this does not show the change caused no regressions there. Latency depends on the provider at the time of each call, so the latency change is not a controlled comparison.

## 5. Known limitations

- There is no delivery-area check: a user can order from a restaurant in another city.
- A server restart leaves in-progress orders at their last status.
- `/api/eval/token` is public, as the contract requires, and there is no rate limiting.
- The order events stream accepts the token as `?token=`, which can appear in access logs.
- Group orders have an API but no web page yet. Voice ordering is not implemented.
