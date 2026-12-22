#!/usr/bin/env node
/**
 * Runs `docker compose` with host ports that are free on this machine.
 *
 *   node scripts/compose.mjs up --build --watch        every service (pnpm dev)
 *   node scripts/compose.mjs up --build --watch api    the API and what it depends on
 *   node scripts/compose.mjs run --rm migrate          the migrations (pnpm db:migrate)
 *
 * Each service tries its usual port first and moves to the next free one. A service that is
 * already running keeps its port, so it is never recreated. A port set in the environment
 * (WEB_PORT=4000) always wins.
 */

import { execFileSync, spawn } from "node:child_process";
import { createServer } from "node:net";
import { fileURLToPath } from "node:url";

const ROOT = fileURLToPath(new URL("..", import.meta.url));

const SERVICES = [
  { name: "web", env: "WEB_PORT", containerPort: 3000, label: "Web app", path: "/" },
  { name: "api", env: "API_PORT", containerPort: 8000, label: "API docs", path: "/docs" },
  { name: "db", env: "POSTGRES_PORT", containerPort: 5432, label: "PostgreSQL", path: "" },
];

const MAX_ATTEMPTS = 100;

function isFree(port) {
  return new Promise((resolve) => {
    const server = createServer()
      .once("error", () => resolve(false))
      .once("listening", () => server.close(() => resolve(true)));
    server.listen(port, "0.0.0.0");
  });
}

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

function assertDockerIsRunning() {
  try {
    execFileSync("docker", ["info"], { stdio: "ignore" });
  } catch {
    console.error("Docker is not running. Start Docker Desktop or OrbStack, then run this again.");
    process.exit(1);
  }
}

assertDockerIsRunning();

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
      ? `postgresql://weather:weather@localhost:${port}/weather`
      : `http://localhost:${port}${service.path}`;
  console.log(`${service.label.padEnd(11)} ${address}`);
}
console.log();

const compose = spawn(
  "docker",
  ["compose", ...process.argv.slice(2)],
  { cwd: ROOT, stdio: "inherit", env: { ...process.env, ...ports } },
);
compose.on("exit", (code) => process.exit(code ?? 0));
for (const signal of ["SIGINT", "SIGTERM"]) {
  process.on(signal, () => compose.kill(signal));
}
