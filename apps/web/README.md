# Web app

> What to install, and how, on macOS, Linux and Windows: [What you need](../../README.md#what-you-need).

Next.js (App Router, Cache Components, React Compiler), Tailwind CSS and shadcn/ui.

- Server Components read the Weather API through a typed client generated from its OpenAPI
  document (`src/lib/api/schema.d.ts`, from `pnpm openapi`), so an API change breaks the type check,
  not the page.
- Collecting runs as a Server Action (`src/app/actions.ts`): it validates the city names with zod,
  calls `POST /v1/collection-runs` and re-renders the page with the result.
- The ranking lives in the URL (`?sort=humidity&order=asc`), so every view can be shared.
- `/weather.csv` and `/charts/<metric>.png` give the CSV and the matplotlib chart of the ranking on
  screen (the chart, its first 50 cities: the API's default); `/api-docs` opens the API reference (Scalar).

| Variable | Default | Used for |
|---|---|---|
| `API_URL` | `http://localhost:8000` | Server-side calls to the API |
| `API_PUBLIC_URL` | `http://localhost:8000` | The link to the API docs |

```bash
pnpm dev          # this app and the API, in Docker
pnpm dev:next     # this app only, on the host
pnpm lint && pnpm typecheck && pnpm test
```
