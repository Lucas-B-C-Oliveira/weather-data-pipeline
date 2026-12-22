/** Helpers shared by the scripts that drive Docker. */

import { execFileSync } from "node:child_process";
import { randomBytes } from "node:crypto";
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { createServer } from "node:net";
import { fileURLToPath } from "node:url";

export const ROOT = fileURLToPath(new URL("..", import.meta.url));

/** Whether nothing listens on this host port. */
export function isFree(port) {
  return new Promise((resolve) => {
    const server = createServer()
      .once("error", () => resolve(false))
      .once("listening", () => server.close(() => resolve(true)));
    server.listen(port, "0.0.0.0");
  });
}

/** The first free host port from `start` upwards. */
export async function firstFreePort(start, attempts = 100) {
  for (let port = start; port < start + attempts; port++) {
    if (await isFree(port)) return port;
  }
  throw new Error(`No free port from ${start} upwards.`);
}

export function assertDockerIsRunning() {
  try {
    execFileSync("docker", ["info"], { stdio: "ignore" });
  } catch {
    console.error("Docker is not running. Start Docker Desktop or OrbStack, then run this again.");
    process.exit(1);
  }
}

/**
 * Makes sure `.env` exists and holds a database password, without ever writing one in the
 * repository: the first run copies `.env.example` and generates a random password. An existing
 * value is never changed, so an existing database keeps working.
 */
export function ensureEnvFile() {
  const envPath = `${ROOT}.env`;
  if (!existsSync(envPath)) {
    writeFileSync(envPath, readFileSync(`${ROOT}.env.example`, "utf8"), { mode: 0o600 });
    console.log("Created .env from .env.example, with a random database password.");
  }
  const content = readFileSync(envPath, "utf8");
  if (/^POSTGRES_PASSWORD=\S+/m.test(content)) return;

  // Hex: safe inside a connection URL without escaping.
  const line = `POSTGRES_PASSWORD=${randomBytes(24).toString("hex")}`;
  const updated = /^POSTGRES_PASSWORD=.*$/m.test(content)
    ? content.replace(/^POSTGRES_PASSWORD=.*$/m, line)
    : `${content.trimEnd()}\n${line}\n`;
  writeFileSync(envPath, updated, { mode: 0o600 });
}
