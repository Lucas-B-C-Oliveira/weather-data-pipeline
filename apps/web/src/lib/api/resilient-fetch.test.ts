import { describe, expect, it, vi } from "vitest";
import { createResilientFetch } from "./resilient-fetch";

const ENDPOINT = "http://api.test/v1/weather";

function setup(...answers: Array<Response | Error>) {
  const send = vi.fn(async (_input: RequestInfo | URL, _init?: RequestInit) => {
    const answer = answers.shift();
    if (!answer) throw new Error("no more answers");
    if (answer instanceof Error) throw answer;
    return answer;
  });
  const sleep = vi.fn(async (_ms: number) => {});
  return { send, sleep, fetch: createResilientFetch({ fetch: send, sleep }) };
}

describe("resilientFetch", () => {
  it("retries a read on 503, with exponential backoff", async () => {
    const { fetch, send, sleep } = setup(
      new Response(null, { status: 503 }),
      new Response(null, { status: 503 }),
      new Response("ok"),
    );

    const response = await fetch(ENDPOINT);

    expect(await response.text()).toBe("ok");
    expect(send).toHaveBeenCalledTimes(3);
    expect(sleep.mock.calls).toEqual([[300], [600]]);
  });

  it("retries a read when the connection is refused (the API restarting)", async () => {
    const { fetch, send } = setup(new TypeError("fetch failed"), new Response("ok"));

    expect((await fetch(ENDPOINT)).status).toBe(200);
    expect(send).toHaveBeenCalledTimes(2);
  });

  it("never retries a read its caller cancelled", async () => {
    const caller = new AbortController();
    caller.abort();
    const { fetch, send } = setup(new DOMException("aborted", "AbortError"), new Response("ok"));

    await expect(fetch(ENDPOINT, { signal: caller.signal })).rejects.toThrow("aborted");
    expect(send).toHaveBeenCalledTimes(1);
  });

  it("does not retry a 500: from our own API it is a bug", async () => {
    const { fetch, send } = setup(new Response(null, { status: 500 }), new Response("ok"));

    expect((await fetch(ENDPOINT)).status).toBe(500);
    expect(send).toHaveBeenCalledTimes(1);
  });

  it("waits as long as Retry-After asks", async () => {
    const { fetch, sleep } = setup(
      new Response(null, { status: 429, headers: { "Retry-After": "2" } }),
      new Response("ok"),
    );

    await fetch(ENDPOINT);

    expect(sleep).toHaveBeenCalledWith(2000);
  });

  it("returns a 429 whose Retry-After is too long to wait for", async () => {
    const { fetch, send } = setup(
      new Response(null, { status: 429, headers: { "Retry-After": "40" } }),
    );

    expect((await fetch(ENDPOINT)).status).toBe(429);
    expect(send).toHaveBeenCalledTimes(1);
  });

  it("gives up after the last retry and returns the last answer", async () => {
    const { fetch, send } = setup(
      new Response(null, { status: 502 }),
      new Response(null, { status: 502 }),
      new Response(null, { status: 502 }),
    );

    expect((await fetch(ENDPOINT)).status).toBe(502);
    expect(send).toHaveBeenCalledTimes(3);
  });

  it("never retries a write: a second collection would collect twice", async () => {
    const { fetch, send } = setup(new Response(null, { status: 503 }));

    const response = await fetch(ENDPOINT, { method: "POST", body: "{}" });

    expect(response.status).toBe(503);
    expect(send).toHaveBeenCalledTimes(1);
  });

  it("never retries an error that cannot recover", async () => {
    const { fetch, send } = setup(new Response(null, { status: 404 }));

    expect((await fetch(ENDPOINT)).status).toBe(404);
    expect(send).toHaveBeenCalledTimes(1);
  });

  it("aborts a call that takes longer than the timeout, without retrying it", async () => {
    const send = vi.fn(
      (_input: RequestInfo | URL, init?: RequestInit) =>
        new Promise<Response>((_resolve, reject) => {
          init?.signal?.addEventListener("abort", () => reject(init.signal?.reason));
        }),
    );
    const fetch = createResilientFetch({ fetch: send, readTimeoutMs: 10 });

    await expect(fetch(ENDPOINT)).rejects.toMatchObject({ name: "TimeoutError" });
    expect(send).toHaveBeenCalledTimes(1);
  });
});
