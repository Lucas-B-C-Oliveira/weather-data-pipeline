#!/usr/bin/env node
/**
 * `pnpm test`: every test of every workspace, the database tests included.
 *
 * Starts a throwaway PostgreSQL in Docker (the compose `test` profile: in memory, on a free port),
 * runs the tests against it, then removes it, whether they pass, fail or are interrupted.
 * Your development database is never touched. Extra arguments go to Turborepo:
 *
 *   pnpm test                    everything
 *   pnpm test --filter api       one workspace
 */

import { execFileSync, spawn } from "node:child_process";
import { fileURLToPath } from "node:url";
import { assertDockerIsRunning, firstFreePort } from "./docker.mjs";

const ROOT = fileURLToPath(new URL("..", import.meta.url));

assertDockerIsRunning();

const port = await firstFreePort(5440);
const env = { ...process.env, TEST_POSTGRES_PORT: String(port) };
const compose = (...args) =>
  execFileSync("docker", ["compose", "--profile", "test", ...args], {
    cwd: ROOT,
    env,
    stdio: ["ignore", "ignore", "inherit"],
  });

const removeDatabase = () => compose("rm", "--stop", "--force", "--volumes", "test-db");

console.log(`Starting a throwaway PostgreSQL on port ${port}…`);
try {
  compose("up", "--detach", "--wait", "test-db");
} catch {
  removeDatabase();
  console.error("The test database did not start.");
  process.exit(1);
}

const tests = spawn("pnpm", ["exec", "turbo", "run", "test", ...process.argv.slice(2)], {
  cwd: ROOT,
  stdio: "inherit",
  env: {
    ...env,
    TEST_DATABASE_URL: `postgresql://weather:weather@localhost:${port}/weather_test`,
  },
});

for (const signal of ["SIGINT", "SIGTERM"]) {
  process.on(signal, () => tests.kill(signal));
}
tests.on("exit", (code) => {
  removeDatabase();
  process.exit(code ?? 1);
});
