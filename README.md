# dispensapp

Self-hosted PWA for one or more households, each with its own **recipe catalog**, the **weekly plan**
(the set of recipes picked for the week) and the **shopping list** generated from it, plus
manual and recurring items (milk, coffee, snacks).

The app itself never scrapes: links added in *Ricette → Da link* are queued and processed by the
separate [recipe-importer](#link-import-recipe-importer) container. External agents can also push
recipes through the API (see [Importing recipes](#importing-recipes-agents)).

## Domain

| Term | Meaning |
|---|---|
| Household | A family. Owns its catalog, products, weeks, lists and imports; nothing is shared with the others. An account belongs to one household. |
| Module | Optional feature switched on per household by the admin: `pets`, `dinder`, `imports` (links). New households start with `imports` only. Switching one off hides it and blocks its API without deleting data. |
| Recipe | Catalog entry (`kind=human` or `kind=pet`). `status=draft` means imported and awaiting human review; drafts are hidden from the catalog until approved. Pet recipes are authored per 1 day and scaled by planned days. |
| Product | Canonical item (`name` lowercased) shared by recipe ingredients and list items. Owns the supermarket **aisle** and the **pantry staple** flag. |
| Pantry staple | Always at home (salt, oil). Excluded from generated lists, shown under "Controlla in dispensa". Common ones are flagged automatically on creation. |
| Week | Manual planning/shopping cycle (`closed_at = NULL` for the single active cycle). Closing it archives the cycle and starts a clean one. |
| Dinder | Tinder-style daily lunch/dinner matcher over the active week's remaining recipes (mains, then sides); matches unlock only when all household members finish. |
| Shopping item | One row of a week's list. `source` is `recipe` (derived from the plan), `recurring` or `manual`. |
| Plan unit | What a week entry is planned and cooked in: a **day** for pet recipes, a **household meal** (the servings set on the household) for human ones. `cooked_units` counts the units prepared so far; `cooked` is true once all are. Cooking never changes the shopping list, which always covers the whole plan. |
| Recurring item | `auto`: added to every new week. `suggest`: offered as a one-tap chip. |

### Shopping list rules

- Recipe-derived rows are recomputed whenever the plan, a planned recipe or a pantry flag changes.
  Rows are matched on `(product, base unit, for_pets)` so pet ingredients stay separate from human
  ones and checked state survives recomputation; a checked row whose quantity grows is unchecked again.
- Human recipe quantities are scaled by `plan servings / recipe servings` (default plan servings:
  the household servings). Pet recipes default to 1 day and scale by planned days.
- Units are normalised to `g` / `ml` (kg, l, cl, dl converted). Kitchen units (cucchiaio…) are
  canonicalised but never converted. Countable units (pieces, mazzetto, barattolo…) are rounded up.
- Manual quick-add parses `2 latte`, `500 g farina`, `farina 1 kg`, `uova x6`, and merges into an
  open non-recipe row for the same product.
- Closing the active week archives it, clears planned recipes (human, sides, pets) and manual items, and seeds the new cycle with `auto` recurring items only.
- Check/uncheck accepts a client timestamp (`at`); the server applies last-write-wins so offline
  replays never override a newer change from the other phone.

## Households and accounts

The admin manages everything in *Altro → Gestisci famiglie* (`/admin`):

- **Households:** create, rename, switch modules, export to ZIP, copy recipes from another household.
  Disabling one blocks sign-in and is reversible. Deleting is permanent, needs a disabled household
  and its name typed in; the household of an admin is protected.
- **Accounts:** inviting someone creates a single-use link (7 days) where they choose a password.
  Password resets work the same way (24 hours) and sign out other devices once used. Accounts are
  disabled rather than deleted, so the household history keeps its names.
- The dashboard shows counts, not content. Exports and recipe copies do give the admin that content.
- `/api/admin` accepts only the browser session, never personal API tokens.

Every member can change the household servings, their display name and their password.

The first account, and any admin, are created from the command line (see [Deployment](#deployment)).

## Layout

```
backend/   FastAPI + SQLModel + Alembic (SQLite, WAL). Serves the API and the built PWA.
frontend/  SvelteKit 3 SPA (adapter-static), native service worker, no UI framework.
importer/  Worker that turns queued links into drafts (scraping, captions, LLM). Own image.
scripts/   Dev helpers (demo seed).
```

## Development

```bash
# backend (http://127.0.0.1:8000)
cd backend
export DISPENSAPP_DATA_DIR=./data DISPENSAPP_COOKIE_SECURE=false DISPENSAPP_API_DOCS=true
echo 'password123' | uv run dispensapp create-user lorenzo --display-name Lorenzo --admin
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

### Household isolation

`tenancy.py` binds each database session to the household of the signed-in user and filters every
ORM query on household data, so endpoints do not add their own conditions. A query without a
household raises. `tests/test_households.py` calls every endpoint from another household and fails
when a new endpoint is not listed there. Core statements (`Model.__table__`) are **not** filtered.

## Deployment

```bash
# Create the data dir first: Docker would create it as root, and the app runs as uid 1000.
mkdir -p data
docker compose up -d --build
echo 'a-long-password' | docker exec -i dispensapp /app/.venv/bin/dispensapp create-user lorenzo --display-name Lorenzo --admin
```

| Variable | Default | Notes |
|---|---|---|
| `DISPENSAPP_DATA_DIR` | `/data` | SQLite database and recipe images. Back up this directory. |
| `DISPENSAPP_COOKIE_SECURE` | `true` | Must stay `true` behind HTTPS. |
| `DISPENSAPP_SESSION_DAYS` | `180` | Login lifetime. |
| `DISPENSAPP_CLIENT_IP_HEADER` | — | Header with the real client address, used to throttle logins. Set it only when a trusted proxy overwrites it (`CF-Connecting-IP` behind Cloudflare); without it all users behind a proxy share one limit. |
| `DISPENSAPP_API_DOCS` | `false` | Serve `/docs` and `/openapi.json`. |
| `DISPENSAPP_IMPORTER_TOKEN` | — | Secret shared with `recipe-importer`. Link import is disabled when empty. |

Failed logins are limited over 15 minutes to 10 per client address and 50 per account (`429` with
`Retry-After`). Existing sessions are not affected, and a restart clears the counters.

Behind Cloudflare Access the app works unchanged (the manifest is requested with credentials so
the PWA stays installable). Bearer-token clients such as the iOS Shortcut also need an Access
service token or a dedicated policy.

Run a single uvicorn worker: change notifications (SSE) are broadcast in-process. The PWA needs
HTTPS to install and to register the service worker. When proxying, disable response buffering
for `/api/events` (Caddy streams it by default).

## API

OpenAPI docs at `/docs` when `DISPENSAPP_API_DOCS=true`. Authentication is either the session cookie
(PWA) or a personal bearer token created in *Altro → Accesso da Scorciatoie e agenti* (`Authorization: Bearer <token>`).

Main endpoints:

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/recipes?kind=&q=&tag=&status=&not_planned_weeks=&sort=` | Catalog search (`kind`: `human` default, or `pet`). |
| `GET` | `/api/recipes/lookup?url=` | Find a recipe by its source URL (404 if absent). |
| `POST` / `PUT` / `DELETE` | `/api/recipes[/{id}]` | Create / replace / delete. |
| `POST` | `/api/recipes/{id}/image` | Multipart image upload. |
| `POST` / `GET` | `/api/imports` | Queue a link (`{"url": "…", "text": "optional pasted text"}`) / list recent imports. |
| `POST` / `DELETE` | `/api/imports/{id}/retry`, `/api/imports/{id}` | Retry a failed import / drop it from the list. |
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
| — | `/api/admin/…` | Households and accounts, see [above](#households-and-accounts). |
| `POST` | `/api/auth/link`, `/api/auth/link/accept` | Read an invitation or reset link / choose the password and sign in. |
| `PATCH` | `/api/household` | Servings of the household; the open week keeps its number of meals. |
| `GET` | `/api/events` | SSE change notifications (`topic`: recipes, week, products, recurring, dinder, imports, household). |

### Link import (recipe-importer)

```
PWA -> POST /api/imports -> importjob table <- claim / complete / fail <- recipe-importer
                                                                            |- web page, YouTube
                                                                            |- STT_BASE_URL (Whisper)
                                                                            `- LLM_BASE_URL
```

| Source | What is imported |
|---|---|
| Recipe websites | Everything, via [recipe-scrapers](https://github.com/hhursev/recipe-scrapers); plain page text as fallback. |
| Cookidoo | Ingredients, servings, time and photo. Steps need a subscription, so the draft links to the original. |
| YouTube, Shorts | Description plus captions in the original language; Whisper when there are none. |
| TikTok, Instagram | Only from text pasted by the user: both require a login. |

- The result is always a draft. Italian structured steps are copied verbatim; the LLM only normalises
  ingredients, tags and flags, and translates foreign recipes.
- The LLM output is checked against the source: skipped ingredients are restored, quantities or
  products that the source does not mention are listed in the notes as "Da controllare", and a catalog
  product is only reused when it matches the source's wording.
- Links are untrusted: the worker refuses private addresses (checked on the resolved IP, redirects
  included) and its token only works on the queue endpoints.
- Jobs stay queued while the LLM is down. A job lost by a crashed worker is recovered at its restart.

| Variable | Default | Notes |
|---|---|---|
| `DISPENSAPP_IMPORTER_TOKEN` | — | Same value as the app. Required. |
| `DISPENSAPP_URL` | `http://dispensapp:8000` | |
| `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL` | `http://llama:8080/v1`, `local`, `gemma-4-E4B` | Any OpenAI-compatible API with JSON Schema output. |
| `LLM_TIMEOUT_SEC` | `600` | |
| `STT_BASE_URL`, `STT_MODEL` | —, Whisper large-v3-turbo | Optional OpenAI-compatible transcription. |

When YouTube stops working, rebuild to get the latest yt-dlp:
`docker compose build --no-cache recipe-importer && docker compose up -d recipe-importer`.

```bash
cd importer && uv run python -m pytest && uv run ruff check .
```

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
