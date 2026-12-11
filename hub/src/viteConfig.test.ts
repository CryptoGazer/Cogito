import { afterEach, describe, expect, it, vi } from "vitest";
import config from "../vite.config";

type Made = { server: { proxy: Record<string, string> } };
const make = () => (config as unknown as (env: { mode: string; command: string }) => Made)({ mode: "development", command: "serve" });

describe("the dev proxy", () => {
  afterEach(() => { vi.unstubAllEnvs(); });
  it("goes to most serve's default port", () => {
    vi.stubEnv("MOST_API", "");
    expect(make().server.proxy["/api"]).toBe("http://127.0.0.1:8765");
  });
  it("follows MOST_API when most serve runs on another port", () => {
    vi.stubEnv("MOST_API", "http://127.0.0.1:8799");
    const proxy = make().server.proxy;
    expect(proxy["/api"]).toBe("http://127.0.0.1:8799");
    expect(proxy["/health"]).toBe("http://127.0.0.1:8799");
  });
});
