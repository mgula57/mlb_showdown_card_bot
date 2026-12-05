# AGENTS.md

This file provides guidance to AI coding agents when working with code in this repository.

## Commands

### Backend (Flask / Python)

```bash
# Run Flask dev server (from repo root)
flask --app app run --debug

# Install Python dependencies
pip install -e .

# Run a specific test script
python tests/test_sets.py
python mlb_showdown_bot/scripts/test_card_generation.py

# CLI entry point
showdown_bot --help
```

### Frontend (React / Vite)

```bash
cd frontend

npm install          # install deps
npm run dev          # dev server on :5173
npm run build        # production build
npm run type-check   # tsc type check (no emit)
npm run lint         # eslint
npm run lint:design  # design-language rules on changed lines (see frontend/DESIGN.md)
```

### Running both together

Flask serves the built frontend at `/` in production. In dev, run Flask on `:5000` and Vite on `:5173` — the frontend proxies API calls to `http://127.0.0.1:5000/api` when `import.meta.env.PROD` is false.

## Required Environment Variables

```
DATABASE_URL_LOGS             # PostgreSQL connection string for the logs DB
DATABASE_URL_ARCHIVE          # PostgreSQL connection string for the archive DB
SUPABASE_URL                  # Supabase project URL
SUPABASE_KEY                  # Supabase anon/service key
GOOGLE_CREDENTIALS            # JSON string for Google service account (Drive image uploads)
GOOGLE_USER_DRIVE_CREDENTIALS # JSON string for Google service account for user image uploads (Optional)
FRONTEND_ORIGIN               # CORS allowed origin (default: http://localhost:5173)
NOTIFICATIONS_TOPIC_SECRET    # Secret for naming each user's Realtime notifications channel (Optional; without it the bell only polls)
```

## Code Style Principles

**DRY is a top priority.** Before adding new code, check whether existing abstractions already handle it. Duplication is a bug.

- **Frontend (React/TypeScript):** 
  - **All UI follows the design language in [`frontend/DESIGN.md`](frontend/DESIGN.md).** Read it before building or restyling any screen. Use its tokens and shared components (`Heading`, `Plate`, `Eyebrow`, `buttonClass`, `fieldClass`, `CustomSelect` sizes, `SearchFrame`, `InlineError`, `CardCommand`, `tabStyles`), never raw Tailwind palette colors, hex values, raw `<h1>`–`<h6>`, `rounded-md` or larger, pills, or soft shadows. Run `npm run lint:design` with lint and type-check. If a new pattern is needed, extend `DESIGN.md` in the same change.
  - Extract repeated JSX patterns into components. If the same visual structure or behavior appears more than once, it belongs in a component in `frontend/src/components/`. Prefer composing existing primitives (`FormDropdown`, `FormInput`, `FormSection`, `FormEnabler`) over inline repetition. On clickable elements like buttons use `cursor-pointer`.
  - When adding elements that rely on loading, prefer including a "skeleton" placeholder for content instead of just a loading spinner. It should occupy similar dimensions that the content that is being loaded will.
- **User-facing copy (UI text, patch notes, socials graphics):** Never mention printing. No "print", "printable", "print-ready", "print sheet", or similar. Describe images as rendered or downloaded instead.
- **Backend (Python):** Prefer classes over standalone functions for anything stateful or logically grouped. Use dataclasses, Pydantic models, or plain classes to encapsulate related data and behavior. Standalone utility functions are fine for pure transformations, but grouping via a class is preferred when there are multiple related operations.

## Architecture

### The card generation pipeline

The core domain is in `mlb_showdown_bot/core/card/`. A card generation request flows:

1. **`app.py`** registers Flask blueprints under `/api`, including `cards_bp` which handles `POST /api/build_custom_card`.
2. **`mlb_showdown_bot/api/cards.py`** extracts form payload and calls `generate_card(**kwargs)`.
3. **`mlb_showdown_bot/core/card/card_generation.py` → `generate_card()`** is the central orchestrator. It:
   - Determines the `Datasource` (MLB_API for 2026+, BREF for older years, or MANUAL).
   - Builds a `StatsPeriod` from `stats_period_type`, `year`, `start_date`/`end_date`, and `split`.
   - Fetches and normalizes player stats into `NormalizedPlayerStats` via `PlayerStatsNormalizer`.
   - Instantiates `ShowdownPlayerCard` (Pydantic model) with all computed fields.
   - Optionally runs historical/in-season trend generation and fetches latest game boxscores.
4. **`mlb_showdown_bot/core/card/showdown_player_card.py`** is the central domain model — a large Pydantic `BaseModel` that holds every field on the card (chart, speed, defense, image metadata, etc.) and renders the final card image using Pillow.

### Stats sources

Stats fetching branches on `Datasource`:
- **MLB_API** (`mlb_showdown_bot/core/card/stats/mlb_stats_api.py`): Used for 2026+ seasons. Hits the MLB Stats API directly. Normalized via `PlayerStatsNormalizer.from_mlb_api()`.
- **BREF** (`mlb_showdown_bot/core/card/stats/baseball_ref_scraper.py`): Scrapes Baseball Reference for historical data. `SPLIT` stat period type only works here (fuzzy-matches against BREF's split tables).
- **MANUAL**: Raw stats dict passed directly in the request payload.

`NormalizedPlayerStats` is the shared intermediate format fed into `ShowdownPlayerCard` regardless of source.

### Sets and Eras

`mlb_showdown_bot/core/card/sets.py` defines `Set` (the card set: `2000`–`2005`, `CLASSIC`, `EXPANDED`) and `Era` (the statistical era a player's year falls in: e.g. `PITCH_CLOCK`, `STATCAST`). Each `Set` has a `baseline_chart` for each `PlayerType`/`Era` combination that determines the on-card stat distribution.

### Year string format

The `year` field is a flexible string parsed by `convert_year_string_to_list()`:
- `"2023"` → single year
- `"2000-2004"` → range
- `"2006+2014+2008"` → multi-year combo (e.g. Super Season)
- `"CAREER"` → all years played

### Flask API blueprints

All blueprints are registered under `/api` in `app.py`:

| Blueprint | File | Key routes |
|-----------|------|-----------|
| `cards_bp` | `api/cards.py` | `POST /build_custom_card`, `POST /build_cards` |
| `search_bp` | `api/search.py` | `GET /players/search`, `/players/clubs` |
| `card_db_bp` | `api/card_db.py` | `GET /cards/search`, `/cards/card`, `/teams/data` |
| `seasons_bp` | `api/seasons.py` | `GET /seasons/list`, `/seasons/<id>/...` |
| `schedule_bp` | `api/schedule.py` | `GET /schedule`, `/game/<pk>/boxscore` |
| `splits_bp` | `api/splits.py` | `GET /splits?season=` |
| `feature_status_bp` | `api/feature_status.py` | `GET /feature_status` |

In-memory caching is done per-blueprint with `dict[str, tuple[data, datetime]]` + a `timedelta` TTL (checked manually on each request). The MLB Stats API client (`mlb_showdown_bot/core/mlb_stats_api/base_client.py`) has its own internal cache keyed by `"{endpoint}:{sorted_params}"`.

### Frontend structure

The frontend is a React 19 + Vite + Tailwind 4 SPA. API calls go through typed functions in `frontend/src/api/`. The main page of interest is the Custom Card Builder:

- **`frontend/src/components/customs/CustomCardBuilder.tsx`** — the entire card builder form. Manages all form state, triggers `buildCustomCard()`, and renders the result.
- **`frontend/src/api/mlbAPI.ts`** — typed fetch wrappers for all backend `/api` routes. Module-level `Map` caches are used for browser-session caching (e.g. `_splitsCache`).
- `FormDropdown`, `FormInput`, `FormSection`, `FormEnabler` are the reusable form primitives consumed by the builder.

### Simulation engine

`mlb_showdown_bot/core/simulation/` plays games and seasons with the cards. [`README.md`](mlb_showdown_bot/core/simulation/README.md) is the code map. [`TABLETOP_RULES.md`](mlb_showdown_bot/core/simulation/TABLETOP_RULES.md) is the official WOTC rules (2004 rulebook and DCI tournament rules), each marked with how the engine compares, plus the product decisions not to follow some of them. Check it before changing game rules, and update it in the same change. A new rule is a `GameRules` field in `rules.py`.

### Databases

Two PostgreSQL connections (separate pools warmed at startup):
- **`DATABASE_URL_LOGS`**: Logs of card generation requests from the web UI.
- **`DATABASE_URL_ARCHIVE`**: Archive of pre-computed card stats used to skip re-scraping for historical seasons. `SPLIT` period type always bypasses the archive.

Supabase is used for auth and for uploading card images.

### Testing

Do NOT run the flask server yourself for testing. Assume the user always has one running themselves

On macOS there is no `timeout` command (it's GNU coreutils), so `timeout 600 python tests/...` fails with exit code 127 and the test never runs. Run the command directly, without `timeout`, and use your tool's own timeout setting to cap it.