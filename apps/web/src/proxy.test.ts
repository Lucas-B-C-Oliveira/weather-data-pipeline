import { NextRequest } from "next/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import { proxy } from "./proxy";

function answer(body: unknown) {
  return vi.fn(async () => new Response(JSON.stringify(body), { status: 200 }));
}

async function visit(path: string, method = "GET") {
  const response = await proxy(new NextRequest(new URL(path, "http://localhost:3000"), { method }));
  return {
    rewrite: response.headers.get("x-middleware-rewrite"),
    redirect: response.headers.get("location"),
    status: response.status,
  };
}

afterEach(() => vi.unstubAllGlobals());

describe("proxy", () => {
  it("lets a city with readings through", async () => {
    vi.stubGlobal("fetch", answer({ items: [{}] }));
    expect(await visit("/cities/geonames%3A2267057")).toMatchObject({
      rewrite: null,
      redirect: null,
    });
  });

  it("asks the API once a minute at most about a city it found with readings", async () => {
    const fetch = answer({ items: [{}] });
    vi.stubGlobal("fetch", fetch);
    await visit("/cities/geonames%3A3451190");
    await visit("/cities/geonames%3A3451190");
    expect(fetch).toHaveBeenCalledOnce();
  });

  it("sends a city with no reading, predefined or not, to the 404 page", async () => {
    vi.stubGlobal("fetch", answer({ items: [] }));
    expect((await visit("/cities/geonames%3A1850147")).rewrite).toMatch(/\/_unknown-city$/);
  });

  it("sends a malformed address to the 404 page instead of failing", async () => {
    vi.stubGlobal("fetch", answer({ items: [{}] }));
    expect((await visit("/cities/%ZZ")).rewrite).toMatch(/\/_unknown-city$/);
  });

  it("redirects an old link by name to its city's id", async () => {
    vi.stubGlobal("fetch", answer([{ id: "geonames:2267057", name: "Lisbon" }]));
    const { status, redirect } = await visit("/cities/Lisbon");
    expect(status).toBe(308);
    expect(redirect).toMatch(/\/cities\/geonames%3A2267057$/);
  });

  it("leaves a Server Action (a POST) alone, asking the API nothing", async () => {
    const fetch = answer({ items: [] });
    vi.stubGlobal("fetch", fetch);
    expect(await visit("/cities/geonames%3A1850147", "POST")).toMatchObject({ rewrite: null });
    expect(fetch).not.toHaveBeenCalled();
  });

  it("lets the page explain when the API cannot be asked", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => Promise.reject(new TypeError("fetch failed"))),
    );
    expect(await visit("/cities/geonames%3A1")).toMatchObject({ rewrite: null, redirect: null });
  });
});
