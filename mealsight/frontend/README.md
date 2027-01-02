# MealSight frontend

React 18, TypeScript, Vite and Tailwind. It talks to the FastAPI backend over REST and one WebSocket (see
[`docs/API_REFERENCE.md`](../docs/API_REFERENCE.md), generated from the backend). The project overview is the
repository's top-level [README](../../README.md).

## Run it

```bash
cd mealsight/frontend
npm ci
npm run dev        # http://localhost:5173
```

`npm run dev` forwards `/api`, `/health` and `/ws` to the backend at `http://localhost:8000` (the dev-server proxy in
`vite.config.ts`), so there is no CORS locally. Start the backend first (top-level README, "Run it"). To point the
proxy elsewhere set `VITE_BACKEND_ORIGIN`.

## Environment

| Variable              | When it is read    | What it does                                                                                                                                                                        |
| --------------------- | ------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `VITE_BACKEND_ORIGIN` | `npm run dev` only | Where the dev proxy forwards to (default `http://localhost:8000`). Never bundled.                                                                                                   |
| `VITE_API_BASE_URL`   | **build time**     | The deployed backend origin (https, no trailing slash). Empty means relative paths, which the dev proxy handles. The WebSocket URL is derived from it. Changing it needs a rebuild. |

See `.env.example` and [`docs/DEPLOYMENT.md`](../docs/DEPLOYMENT.md). A missing `VITE_API_BASE_URL` on a deployed build
shows as the waking notice forever, because the page asks its own domain for `/health`.

## Checks

```bash
npm run check   # typecheck, eslint (no warnings allowed), prettier, vitest, production build
```

Run `npm run check`, not a bare `tsc`: the project uses `tsc -b`. Individual steps: `typecheck`, `lint`, `format:check`,
`test`, `build`. CI runs the same steps on Node 20.

## Layout

| Path                        | What is in it                                                                                                                                                                                                                                                                                                                          |
| --------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `src/pages/`                | One file per route: Home (the recommendation), Pantry, MealPlan, GroceryList, History, Profile, Recipe, NotFound, and Preview (a design-system page). Routes are declared in `src/App.tsx`.                                                                                                                                            |
| `src/components/`           | By feature (`recommend`, `pantry`, `grocery`, `mealplan`, `recipe`, `profile`, `history`, `kept`, `onboarding`, `sufficiency`, `layout`, `common`), and `primitives/` for the shared pieces (Button, Well, Ticket, Strip, Stamp, FillBar, EmptyState, DietMarks). New screens use the primitives; they do not add new styling systems. |
| `src/api/`                  | One module per backend area, over a single `client.ts` that owns the base URL and error shape.                                                                                                                                                                                                                                         |
| `src/hooks/useWebSocket.ts` | The recommendation stream: progress events, the final result, and the "server still starting" states.                                                                                                                                                                                                                                  |
| `src/lib/`                  | Pure logic with its own tests: expiry, grocery text, units, plurals, cook display and so on.                                                                                                                                                                                                                                           |
| `src/assets/`               | Fonts (Public Sans, IBM Plex Mono, under the SIL Open Font License, licences alongside), Noto emoji icons (licence alongside), illustrations, textures.                                                                                                                                                                                |

## Things that are generated or shared with the backend

- `src/lib/unitData.generated.ts` comes from the backend's unit tables (`scripts/gen_unit_data.py`), so the browser and
  the server agree on what counts as a unit. A test fails if it drifts.
- `src/lib/plurals.ts` is a line-for-line port of the backend's `utils/plurals.py`. Both are tested against the same
  vectors in `test_data/plural_vectors.json`.

## Where things are kept

The browser keeps (in `localStorage`) a local profile, the onboarding flag, and a confirmed meal plan; the pantry,
grocery list, history and learned preferences live in the backend's databases. On the free demo those are wiped at each restart (see
[`docs/SECURITY_AND_PRIVACY.md`](../docs/SECURITY_AND_PRIVACY.md)).
