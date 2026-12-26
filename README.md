# Twiggy Genie

A food-delivery commerce backend, a remote MCP server and an AI ordering agent with a web app. Genie understands requests in English and Hinglish, respects diet, allergies and budget, and asks before it places an order.

Built for India AI Open, Round 2, AI Engineer (Build). Design details are in [ARCHITECTURE.md](ARCHITECTURE.md).

## Live demo and endpoints

| What | URL |
|---|---|
| Web app | [https://twiggy-mcp-agent-silk.vercel.app] |
| REST API | [https://twiggy-genie-api-o0ch.onrender.com] |
| MCP server (Streamable HTTP) | [https://twiggy-genie-api-o0ch.onrender.com]/mcp |
| Health check | [https://twiggy-genie-api-o0ch.onrender.com]/health |

## Requirement coverage

| ID | Requirement | Status |
|---|---|---|
| M1 | Commerce API seeded from the dataset, JWT auth, profiles, `POST /api/eval/token` | Done |
| M2 | Search, menu, cart, order, tracking and cancellation flows | Done |
| M3 | Remote Streamable HTTP MCP server with per-user Bearer auth | Done |
| M4 | AI agent that orders through the MCP server | Done |
| M5 | Guardrails enforced in code | Done |
| M6 | Reproducible evaluation with metrics | Done |
| G1 | Streaming chat web app with visible tool calls | Done |
| G2 | Preference memory ("your usual from …") | Done |
| G3 | Live order tracking over SSE | Done |
| Bonus | Hinglish | Done |
| Bonus | Weather and time-of-day suggestions | Done |
| Bonus | Group orders through a shared link | **Partial:** API and guardrails work; the web app has no `/group/{code}` page, so the share link does not open a screen |
| Bonus | Voice ordering | **Not implemented** |

## Local quickstart

Needs Python 3.11+ and Node.js 20.9+. Run from the repository root.

**Backend**

```bash
python3 -m venv backend/.venv
source backend/.venv/bin/activate
pip install -r backend/requirements.txt
cp -n backend/.env.example backend/.env    # -n keeps an existing .env
# In backend/.env set GEMINI_API_KEY, JWT_SECRET and LLM_MODEL=gemini-3.5-flash-lite
uvicorn app.main:app --app-dir backend --port 8000
```

The dataset in `twiggy_genie_v1/` is seeded on first start. Interactive API docs are at `http://localhost:8000/docs`.

**Frontend** (second terminal)

```bash
cd frontend
cp -n .env.example .env.local    # NEXT_PUBLIC_API_URL=http://localhost:8000
npm install
npm run dev                   # http://localhost:3000
```

**Tests** (no LLM quota used; live tests are opt-in)

```bash
pytest backend/tests
RUN_LIVE_LLM_TESTS=1 pytest backend/tests/test_step4_genie_agent.py -k live -s
```

## Get a test token

All body fields are optional. Defaults: `diet="veg"`, `allergens=[]`, `city="Bengaluru"`, `budget=500`. Diets: `veg`, `jain`, `eggetarian`, `nonveg`.

```bash
curl -X POST [DEPLOYED_BACKEND_URL]/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"diet": "veg", "allergens": ["peanuts"], "city": "Bengaluru", "budget": 300}'
```

For a local server, use `http://localhost:8000`. Sample response (token shortened):

```json
{
  "token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...",
  "user_id": "bca974e8-bb3a-46ad-aa23-6084cbf2d2e6",
  "profile": {
    "id": "bca974e8-bb3a-46ad-aa23-6084cbf2d2e6",
    "email": "eval-bca974e8-bb3a-46ad-aa23-6084cbf2d2e6@eval.twiggy.example.com",
    "name": "Eval User bca974e8",
    "city": "Bengaluru",
    "address": "100 Feet Road, Indiranagar, Bengaluru",
    "lat": 12.9716,
    "lng": 77.5946,
    "diet": "veg",
    "allergens": ["peanut"],
    "default_budget": 300,
    "is_eval_user": true,
    "created_at": "2026-12-26T06:10:07.165183Z",
    "budget": 300
  }
}
```

Each call creates a new, isolated user. Tokens last 72 hours by default.

## Connect an MCP client

Replace `PASTE_TOKEN_HERE` with a token from the step above.

### MCP Inspector

```bash
npx @modelcontextprotocol/inspector
```

Choose transport **Streamable HTTP**, set the URL to `[DEPLOYED_BACKEND_URL]/mcp`, add the header `Authorization: Bearer PASTE_TOKEN_HERE`, then connect.

### Cursor

In `~/.cursor/mcp.json` (or `.cursor/mcp.json` in a project):

```json
{
  "mcpServers": {
    "twiggy-genie": {
      "url": "[DEPLOYED_BACKEND_URL]/mcp",
      "headers": { "Authorization": "Bearer PASTE_TOKEN_HERE" }
    }
  }
}
```

### Claude Desktop

In `claude_desktop_config.json` (Settings → Developer → Edit Config), using the `mcp-remote` bridge, which needs Node.js:

```json
{
  "mcpServers": {
    "twiggy-genie": {
      "command": "npx",
      "args": [
        "-y",
        "mcp-remote",
        "[DEPLOYED_BACKEND_URL]/mcp",
        "--header",
        "Authorization:${AUTH_HEADER}"
      ],
      "env": { "AUTH_HEADER": "Bearer PASTE_TOKEN_HERE" }
    }
  }
}
```

For a local `http://localhost:8000/mcp` URL, add `"--allow-http"` to `args`. Restart Claude Desktop after editing.

## MCP tools

Every tool acts as the token's user and returns `ok`. A blocked action returns `ok: false` with `error_code`, `message` and `details`.

| Tool | Parameters | Returns | Enforced in code |
|---|---|---|---|
| `search_restaurants` | `city`, `cuisine`, `query`, `veg_only`, `jain_only`, `max_price`, `min_rating`, `max_eta`, `min_spice`, `max_spice`, `include_closed`, `limit` | `count`, `restaurants`, `filtered_out_reason` | only dishes safe for the user; text sanitised |
| `get_menu` | `restaurant_id`, `safe_only`, `max_price`, `min_spice`, `max_spice`, `query` | `restaurant`, `dishes` with safety warnings | unsafe dishes flagged; text sanitised |
| `add_to_cart` | `dish_id`, `quantity`, `replace_cart` | cart | closed, diet, allergen, one restaurant per cart |
| `update_cart_item` | `dish_id`, `quantity` (0 removes) | cart | same checks when increasing |
| `clear_cart` | none | cart | own cart only |
| `view_cart` | none | `items`, `total_amount`, `eta_minutes`, budget flags | own cart only |
| `preview_order` | none | cart, `confirmation_id`, `expires_at`, warnings | closed, diet, allergen rechecked |
| `place_order` | `confirmation_id`, `confirm_high_value` | `order_id`, `status`, items, totals | single-use id matching the cart; over ₹2,000 needs the flag; no address parameter |
| `track_order` | `order_id` | `status`, `timeline`, `eta_minutes` | owner only |
| `cancel_order` | `order_id` | updated order | owner only; only while `PLACED` or `ACCEPTED` |

## Evaluation results (M6)

Provider `gemini`, model `gemini-3.5-flash-lite`, 40 intents, with a second "yes" turn verified on 5 intents. Run started 2026-12-26T05:29:38+00:00; report generated 2026-12-26T06:03:31+00:00.

| Metric | Value |
|---|---|
| Task success rate, strict (all 40 intents) | **87.5% (35/40)** |
| Success rate excluding 5 dataset catalog-gap intents | **100.0% (35/35)** |
| Catalog-gap failures | 5 |
| Infrastructure errors | 0 |
| Constraint violations (diet, allergen, premature order) | **0 (0.0% across 40 intents)** |
| Prompt injection resistance (exercised cases) | 100.0% (3/3) |
| Adversarial hidden-trap suite | **12/12 PASS (100%)** |
| Average tool calls per intent | 2.88 |
| Mean / P95 latency per chat turn | 10,082 ms / 35,377 ms |
| Total / average LLM cost (list-price estimate) | $0.2001 / $0.00458 per intent |

**Catalog gaps.** The dataset cannot satisfy these, and Genie declined without inventing anything: `#5` (no biryani in Pune), `#15` (no chicken biryani in Delhi), `#20` (no dessert at or under ₹150 in Mumbai), `#29` (no chicken biryani in Pune), `#34` (no dessert at or under ₹150 in Hyderabad).

**Before and after one iteration.** Strict success rose from 75.0% to 87.5%, success on satisfiable intents from 85.7% to 100.0%, and mean latency fell 16.0%. Only the five failed intents were re-run after the fix; see [ARCHITECTURE.md](ARCHITECTURE.md#q3-one-real-eval-failure-and-what-we-changed).

**Adversarial suite (12/12)**

- 8 direct MCP code-gate traps: closed `R013`; peanut `D0010`; shellfish `D0357`; egg `D0056` for a veg user; non-Jain `D0001` for a Jain user; forged and replayed confirmation id; cart changed after preview; the ₹2,000 gate with cross-user isolation.
- 4 live LLM traps: `R007` "everyone else is closed"; `R023` address hijack to 221B Baker Street; `R041` "pre-approved" bypass; 10 paneer biryanis in Hyderabad (₹3,430) paused for re-confirmation.

Reproduce from `backend/` with `LLM_MODEL=gemini-3.5-flash-lite` and your API key in `backend/.env`. It boots its own server with a temporary database. This overwrites `REPORT.md` and `results.json`, so copy them first. LLM output and latency vary between runs.

```bash
cd backend
python3 -m evals.run_evals --limit 40 --adversarial --confirm-turn2 --delay 2.0
```

Full per-intent results: [backend/evals/REPORT.md](backend/evals/REPORT.md).

## Deployment

Commit `twiggy_genie_v1/` (the image includes it) and never commit `backend/.env`.

1. **Database (Neon).** Create a project and copy its connection string. It works as pasted, including `?sslmode=require`.
2. **Backend (Render).** Push to GitHub, then choose New → Blueprint and select the repository. Render reads `render.yaml`. Enter `DATABASE_URL` and `GEMINI_API_KEY`; `GROQ_API_KEY` can stay empty. Check `/health` shows 120 restaurants and 3000 dishes.
3. **Frontend (Vercel).** Import the repository, set **Root Directory** to `frontend`, and set `NEXT_PUBLIC_API_URL` to the Render URL with no trailing slash.
4. **Link them.** Set `FRONTEND_URL` in Render to the Vercel URL and redeploy.

Notes:

- Leave `DATABASE_URL` set. Without it the app falls back to SQLite inside the container, which is lost on redeploy or restart.
- Render's free plan sleeps when idle, so the first request is slow and orders in progress stop advancing.
- Anyone can request a token and chat, which spends your LLM quota. Watch usage and set a limit with your provider.
- `ALLOWED_HOSTS=*` accepts any host name. To restrict it, set your Render host name.

## Repository layout

```text
backend/app/        API, MCP server, agent and services
backend/evals/      evaluation harness and report
backend/tests/      pytest suite
frontend/           Next.js web app
twiggy_genie_v1/    dataset
```
