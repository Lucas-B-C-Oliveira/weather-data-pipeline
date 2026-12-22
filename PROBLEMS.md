# Problems

- 2026-12-22: shadcn init imported `cn` from an unknown npm package named `cn`. Replaced with the standard `clsx` + `tailwind-merge` helper in `apps/web/src/lib/utils.ts`. Resolved; should not return unless `shadcn init` is run again (components import `@/lib/utils`).
- 2026-12-22: the old project used 4 cities that are not in the exercise's attached list (São Paulo, Cairo, Toronto, Mexico City) and left out Moscow and Rio de Janeiro. `apps/api/src/weather/cities.py` now holds exactly the attached list. Resolved; `test_runs.py` and `test_cli.py` depend on it.
- 2026-12-22: Next.js dev logged "unstable value Date.now() while prerendering" on every page load (Cache Components). Cause: the API fetches ran during prerender. Fix: `await connection()` before every API read in `apps/web/src/lib/weather.ts`, and relative times computed in the browser (`components/time-ago.tsx`). Resolved; should not return while API reads go through `request()`.
