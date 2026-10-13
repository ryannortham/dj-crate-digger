# Crate Digger UI

React 19 + Vite + Tailwind front end for the FastAPI backend in `crate_digger/api.py`.

- `npm run dev` serves on :5173 and proxies `/api` to `localhost:8000` (or run `make web` from the repo root).
- `npm run lint`, `npm test` (Vitest) and `npm run build` before committing.
- Pages live in `src/pages/` (Queue, Dig, Reviewed, Taste, Config); API calls go through `src/lib/api.ts`.
- `src/components/ui/` holds shadcn/ui primitives (see `components.json`).
