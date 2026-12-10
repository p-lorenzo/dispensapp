# dispensapp

Self-hosted PWA for a two-person household: a shared **recipe catalog**, the **weekly plan**
(the set of recipes picked for the week) and the **shopping list** generated from it, plus
manual and recurring items (milk, coffee, snacks).

Recipe ingestion from TikTok / Instagram / websites is out of scope for the app itself: an
external agent on a machine with an LLM harness extracts recipes and pushes them through the
API (see [Importing recipes](#importing-recipes-agents)).

## Domain

| Term | Meaning |
|---|---|
| Recipe | Catalog entry (`kind=human` or `kind=pet`). `status=draft` means imported and awaiting human review; drafts are hidden from the catalog until approved. Pet recipes are authored per 1 day and scaled by planned days. |
| Product | Canonical item (`name` lowercased) shared by recipe ingredients and list items. Owns the supermarket **aisle** and the **pantry staple** flag. |
| Pantry staple | Always at home (salt, oil). Excluded from generated lists, shown under "Controlla in dispensa". Common ones are flagged automatically on creation. |
| Week | Manual planning/shopping cycle (`closed_at = NULL` for the single active cycle). Closing it archives the cycle and starts a clean one. |
| Dinder | Tinder-style daily lunch/dinner matcher over the active week's remaining recipes (mains, then sides); matches unlock only when all household members finish. |
| Shopping item | One row of a week's list. `source` is `recipe` (derived from the plan), `recurring` or `manual`. |
| Plan unit | What a week entry is planned and cooked in: a **day** for pet recipes, a **household meal** (`DISPENSAPP_HOUSEHOLD_SERVINGS` servings) for human ones. `cooked_units` counts the units prepared so far; `cooked` is true once all are. Cooking never changes the shopping list, which always covers the whole plan. |
| Recurring item | `auto`: added to every new week. `suggest`: offered as a one-tap chip. |

### Shopping list rules

- Recipe-derived rows are recomputed whenever the plan, a planned recipe or a pantry flag changes.
  Rows are matched on `(product, base unit, for_pets)` so pet ingredients stay separate from human
  ones and checked state survives recomputation; a checked row whose quantity grows is unchecked again.
- Human recipe quantities are scaled by `plan servings / recipe servings` (default plan servings:
  `DISPENSAPP_HOUSEHOLD_SERVINGS`). Pet recipes default to 1 day and scale by planned days.
- Units are normalised to `g` / `ml` (kg, l, cl, dl converted). Kitchen units (cucchiaio…) are
  canonicalised but never converted. Countable units (pieces, mazzetto, barattolo…) are rounded up.
- Manual quick-add parses `2 latte`, `500 g farina`, `farina 1 kg`, `uova x6`, and merges into an
  open non-recipe row for the same product.
- Closing the active week archives it, clears planned recipes (human, sides, pets) and manual items, and seeds the new cycle with `auto` recurring items only.
- Check/uncheck accepts a client timestamp (`at`); the server applies last-write-wins so offline
  replays never override a newer change from the other phone.

## Layout

```
backend/   FastAPI + SQLModel + Alembic (SQLite, WAL). Serves the API and the built PWA.
frontend/  SvelteKit 3 SPA (adapter-static), native service worker, no UI framework.
scripts/   Dev helpers (demo seed).
```

## Development

```bash
# backend (http://127.0.0.1:8000)
cd backend
export DISPENSAPP_DATA_DIR=./data DISPENSAPP_COOKIE_SECURE=false
echo 'password123' | uv run dispensapp create-user lorenzo --display-name Lorenzo
uv run uvicorn dispensapp.main:app --reload
uv run pytest && uv run ruff check src tests

# frontend (http://127.0.0.1:5173, proxies /api to :8000)
cd frontend
pnpm install && pnpm dev
pnpm check

# demo data
scripts/seed-demo.sh http://127.0.0.1:8000 lorenzo password123
```

Schema changes: edit `backend/src/dispensapp/models.py`, then generate a migration:

```bash
cd backend && DISPENSAPP_DATA_DIR=./data uv run python -c \
  "from alembic import command; from dispensapp.db import alembic_config; \
   command.revision(alembic_config(), message='describe change', autogenerate=True)"
```

Migrations run automatically at startup.

## Deployment

```bash
# Create the data dir first: Docker would create it as root, and the app runs as uid 1000.
mkdir -p data
docker compose up -d --build
echo 'a-long-password' | docker exec -i dispensapp /app/.venv/bin/dispensapp create-user lorenzo --display-name Lorenzo
```

| Variable | Default | Notes |
|---|---|---|
| `DISPENSAPP_DATA_DIR` | `/data` | SQLite database and recipe images. Back up this directory. |
| `DISPENSAPP_HOUSEHOLD_SERVINGS` | `2` | Default servings when a recipe is added to the week. |
| `DISPENSAPP_COOKIE_SECURE` | `true` | Must stay `true` behind HTTPS. |
| `DISPENSAPP_SESSION_DAYS` | `180` | Login lifetime. |

Behind Cloudflare Access the app works unchanged (the manifest is requested with credentials so
the PWA stays installable). Bearer-token clients such as the iOS Shortcut also need an Access
service token or a dedicated policy.

Run a single uvicorn worker: change notifications (SSE) are broadcast in-process. The PWA needs
HTTPS to install and to register the service worker. When proxying, disable response buffering
for `/api/events` (Caddy streams it by default).

## API

OpenAPI docs at `/docs`. Authentication is either the session cookie (PWA) or a personal bearer
token created in *Altro → Accesso da Scorciatoie e agenti* (`Authorization: Bearer <token>`).

Main endpoints:

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/recipes?kind=&q=&tag=&status=&not_planned_weeks=&sort=` | Catalog search (`kind`: `human` default, or `pet`). |
| `GET` | `/api/recipes/lookup?url=` | Find a recipe by its source URL (404 if absent). |
| `POST` / `PUT` / `DELETE` | `/api/recipes[/{id}]` | Create / replace / delete. |
| `POST` | `/api/recipes/{id}/image` | Multipart image upload. |
| `GET` | `/api/weeks/active` | Active cycle (created on demand). |
| `POST` | `/api/weeks/active/close` | Archive active cycle and open a fresh one. |
| `POST` / `PATCH` / `DELETE` | `/api/weeks/{id}/recipes[/{recipe_id}]` | Plan edits. |
| `GET` | `/api/weeks/{id}/shopping` | List grouped by aisle, suggestions, pantry check. |
| `POST` | `/api/weeks/{id}/shopping/items` | `{"text": "2 latte"}` quick add. |
| `PATCH` | `/api/shopping/items/{id}` | `{"checked": true, "at": "<ISO timestamp>"}`. |
| `GET` | `/api/dinder/today` | Today's lunch & dinner Dinder state and matches (once all members finish). |
| `POST` | `/api/dinder/today/{meal_slot}/votes` | Record a swipe (`{"recipe_id": 1, "liked": true}`). |
| `DELETE` | `/api/dinder/today/{meal_slot}/votes/last` | Undo last swipe before results are revealed. |
| `POST` | `/api/dinder/today/{meal_slot}/reset` | Reset swipes (`{"scope": "me" | "all"}`). |
| `GET` | `/api/events` | SSE change notifications (`topic`: recipes, week, products, recurring, dinder). |

### Importing recipes (agents)

Agents import recipes as **drafts** so a human reviews them in the app before they reach the
catalog:

```bash
curl -X POST "$BASE/api/recipes" \
  -H "Authorization: Bearer $DISPENSAPP_TOKEN" -H 'Content-Type: application/json' \
  -d '{
    "title": "Hummus di ceci",
    "status": "draft",
    "source_type": "tiktok",
    "source_url": "https://www.tiktok.com/@user/video/123",
    "image_url": "https://…/thumbnail.jpg",
    "servings": 4,
    "prep_minutes": 15,
    "tags": ["legumi", "veloce"],
    "steps_md": "1. Frulla i ceci…\n2. …",
    "ingredients": [
      {"name": "ceci", "qty": 400, "unit": "g", "aisle": "Legumi e conserve", "raw_text": "400g di ceci lessati"},
      {"name": "sale", "unit": "q.b."}
    ]
  }'
```

- `source_url` is unique: a second import returns `409` with the existing `id`. Check first with
  `GET /api/recipes/lookup?url=…` to skip links already imported.
- `image_url` is downloaded and stored by the server; failures do not block the import.
- `name` should be the plain product (singular/plural as on a shopping list, no quantities);
  details go in `note`, the original line in `raw_text`.
- `aisle` is a hint used only when the product is new. Valid values: `GET /api/aisles`.
