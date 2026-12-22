/** Helpers shared by the scripts that drive Docker. */

import { execFileSync } from "node:child_process";
import { createServer } from "node:net";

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
