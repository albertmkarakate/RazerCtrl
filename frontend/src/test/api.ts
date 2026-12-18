import { vi } from 'vitest';

/** A route's response: a value sent as JSON, a Response, or a function of the request body. */
type Reply = unknown | ((body: unknown, url: URL) => unknown);
export interface Call {
  method: string;
  path: string;
  body: unknown;
}

/** Requests that matched no route in the current test; the setup file fails the test on any. */
export const unexpected: string[] = [];

const json = (value: unknown, status = 200) =>
  new Response(JSON.stringify(value), { status, headers: { 'Content-Type': 'application/json' } });

/**
 * Stand in for the backend: `routes` maps "GET /devices" (or just "/devices" for a GET) to what it
 * answers. Paths are without /api. Returns the requests made, in order.
 */
export function mockApi(routes: Record<string, Reply> = {}) {
  const calls: Call[] = [];
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input), 'http://localhost');
    const method = (init?.method ?? 'GET').toUpperCase();
    const path = decodeURIComponent(url.pathname).replace(/^\/api/, '');
    const body = typeof init?.body === 'string' ? JSON.parse(init.body) : undefined;
    calls.push({ method, path, body });
    const key = `${method} ${path}`;
    const reply = key in routes ? routes[key] : method === 'GET' && path in routes ? routes[path] : undefined;
    if (reply === undefined) {
      unexpected.push(key);
      return json({ detail: `No test response for ${key}` }, 404);
    }
    const value = typeof reply === 'function' ? await reply(body, url) : reply;
    return value instanceof Response ? value : json(value);
  });
  vi.stubGlobal('fetch', fetchMock);
  return { calls, fetch: fetchMock };
}

export { json };
