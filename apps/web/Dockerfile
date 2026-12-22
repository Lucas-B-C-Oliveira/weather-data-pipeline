# syntax=docker/dockerfile:1
# Build context: the repository root, because the web app belongs to a pnpm workspace.

FROM node:24-alpine AS base
RUN npm install --global pnpm@10.28.1 turbo@2.11.17
ENV NEXT_TELEMETRY_DISABLED=1
WORKDIR /repo

# ---- prune: keep only what the web app needs, so unrelated changes keep the cache ----
FROM base AS prune
COPY . .
RUN turbo prune web --docker

# ---- deps: install from the pruned lockfile ----
FROM base AS deps
COPY --from=prune /repo/out/json/ .
RUN --mount=type=cache,id=pnpm,target=/root/.local/share/pnpm/store pnpm install --frozen-lockfile

# ---- dev: `docker compose watch` syncs the code and Next.js reloads it ----
FROM deps AS dev
COPY --from=prune /repo/out/full/ .
WORKDIR /repo/apps/web
EXPOSE 3000
CMD ["pnpm", "dev:next", "--hostname", "0.0.0.0"]

# ---- build ----
FROM deps AS build
COPY --from=prune /repo/out/full/ .
RUN turbo run build --filter=web

# ---- runtime: the standalone server only, as a non-root user ----
FROM node:24-alpine AS runtime
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 HOSTNAME=0.0.0.0 PORT=3000
WORKDIR /app
COPY --from=build --chown=node:node /repo/apps/web/.next/standalone ./
COPY --from=build --chown=node:node /repo/apps/web/.next/static ./apps/web/.next/static
COPY --from=build --chown=node:node /repo/apps/web/public ./apps/web/public
USER node
EXPOSE 3000
CMD ["node", "apps/web/server.js"]
