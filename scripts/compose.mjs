#!/usr/bin/env node
/**
 * Runs `docker compose` with host ports that are free on this machine.
 *
 *   node scripts/compose.mjs --prod up --build         every service, production images (pnpm start)
 *   node scripts/compose.mjs up --build --watch        every service, hot reload (pnpm dev)
 *   node scripts/compose.mjs up --build --watch api    the API and what it depends on
 *   node scripts/compose.mjs run --rm --build setup weather-db migrate   the migrations (pnpm db:migrate)
 *
 * Each service tries its usual port first and moves to the next free one. A service that is
 * already running keeps its port, so it is never recreated. A port set in the environment
 * (WEB_PORT=4000) always wins.
 */

import { execFileSync, spawn } from "node:child_process";
import { assertDockerIsRunning, ensureEnvFile, isFree, ROOT } from "./docker.mjs";

const SERVICES = [
  { name: "web", env: "WEB_PORT", containerPort: 3000, label: "Web app", path: "/" },
  { name: "api", env: "API_PORT", containerPort: 8000, label: "API docs", path: "/docs" },
  { name: "db", env: "POSTGRES_PORT", containerPort: 5432, label: "PostgreSQL", path: "" },
];

const MAX_ATTEMPTS = 100;

/** The host port of a container of this project that is already running, if any. */
function runningPort(service) {
  try {
    const mapping = execFileSync(
      "docker",
      ["compose", "port", service.name, String(service.containerPort)],
      { cwd: ROOT, stdio: ["ignore", "pipe", "ignore"] },
    ).toString();
    return Number(mapping.trim().split(":").pop()) || null;
  } catch {
    return null;
  }
}

async function choosePort(service, taken) {
  if (process.env[service.env]) return Number(process.env[service.env]);
  const running = runningPort(service);
  if (running) return running;

  for (let port = service.containerPort; port < service.containerPort + MAX_ATTEMPTS; port++) {
    if (!taken.has(port) && (await isFree(port))) return port;
  }
  throw new Error(`No free port for ${service.name} from ${service.containerPort} upwards.`);
}

assertDockerIsRunning();
ensureEnvFile();
// A port set in `.env` forces it, as `.env.example` says; one set in the shell wins over `.env`
// (process.loadEnvFile never overrides a variable already set).
process.loadEnvFile(`${ROOT}/.env`);

const taken = new Set();
const ports = {};
for (const service of SERVICES) {
  const port = await choosePort(service, taken);
  taken.add(port);
  ports[service.env] = String(port);
}

for (const service of SERVICES) {
  const port = ports[service.env];
  const address =
    service.name === "db"
      ? `postgresql://localhost:${port} (user and password in .env)`
      : `http://localhost:${port}${service.path}`;
  console.log(`${service.label.padEnd(11)} ${address}`);
}
console.log();

// `--prod` layers docker-compose.prod.yml on top: production images, no hot reload.
const args = process.argv.slice(2);
const production = args[0] === "--prod";
const files = production ? ["-f", "docker-compose.yml", "-f", "docker-compose.prod.yml"] : [];
const compose = spawn(
  "docker",
  ["compose", ...files, ...(production ? args.slice(1) : args)],
  { cwd: ROOT, stdio: "inherit", env: { ...process.env, ...ports } },
);
compose.on("exit", (code) => process.exit(code ?? 0));
for (const signal of ["SIGINT", "SIGTERM"]) {
  process.on(signal, () => compose.kill(signal));
}
