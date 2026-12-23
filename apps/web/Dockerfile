# syntax=docker/dockerfile:1.22.0@sha256:4a43a54dd1fedceb30ba47e76cfcf2b47304f4161c0caeac2db1c61804ea3c91
# Build context: the repository root, because the web app belongs to a pnpm workspace.

FROM node:26.15.1-alpine@sha256:5f34ae846dc28d3666d2929d94301a3cf79ca946c36f467525ee869dfb171e33 AS base
# Kept by hand at the versions of package.json (packageManager, devDependencies). Dependabot
# updates nothing here: it ignores the Node image (dependabot.yml), which moves by hand with
# .node-version.
RUN npm install --global pnpm@10.34.10 turbo@2.11.17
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
FROM node:26.15.1-alpine@sha256:5f34ae846dc28d3666d2929d94301a3cf79ca946c36f467525ee869dfb171e33 AS runtime
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 HOSTNAME=0.0.0.0 PORT=3000
WORKDIR /app
COPY --from=build --chown=node:node /repo/apps/web/.next/standalone ./
COPY --from=build --chown=node:node /repo/apps/web/.next/static ./apps/web/.next/static
USER node
EXPOSE 3000
CMD ["node", "apps/web/server.js"]
