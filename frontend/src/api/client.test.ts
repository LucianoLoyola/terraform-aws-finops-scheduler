import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import {
  ApiError,
  changePassword,
  clearToken,
  getToken,
  listRules,
  login,
  setToken,
} from "./client";

// Helper to build a fetch Response-like object.
function jsonResponse(
  status: number,
  body: unknown,
): Response {
  const text = body === undefined ? "" : JSON.stringify(body);
  return {
    ok: status >= 200 && status < 300,
    status,
    text: () => Promise.resolve(text),
  } as unknown as Response;
}

describe("api/client", () => {
  let assignMock: ReturnType<typeof vi.fn>;
  const originalLocation = window.location;

  beforeEach(() => {
    localStorage.clear();
    // jsdom's location.assign is not directly spy-able, so replace the whole
    // location object with a stub exposing a mock assign and a non-login path
    // (so the redirect-on-401 logic actually fires).
    assignMock = vi.fn();
    Object.defineProperty(window, "location", {
      configurable: true,
      value: {
        ...originalLocation,
        pathname: "/instances",
        assign: assignMock,
      },
    });
  });

  afterEach(() => {
    Object.defineProperty(window, "location", {
      configurable: true,
      value: originalLocation,
    });
    vi.restoreAllMocks();
  });

  it("does not attach Authorization on login and stores nothing itself", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValue(jsonResponse(200, { token: "jwt-1", expires_in: 900 }));
    vi.stubGlobal("fetch", fetchMock);

    const res = await login("ops", "secret");
    expect(res.token).toBe("jwt-1");

    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("/api/login");
    const headers = init.headers as Record<string, string>;
    expect(headers.Authorization).toBeUndefined();
    // login() does not persist the token; the caller does.
    expect(getToken()).toBeNull();

    vi.unstubAllGlobals();
  });

  it("attaches the stored JWT as a Bearer token on authenticated calls", async () => {
    setToken("jwt-abc");
    const fetchMock = vi
      .fn()
      .mockResolvedValue(jsonResponse(200, { rules: [] }));
    vi.stubGlobal("fetch", fetchMock);

    await listRules();

    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("/api/rules");
    const headers = init.headers as Record<string, string>;
    expect(headers.Authorization).toBe("Bearer jwt-abc");

    vi.unstubAllGlobals();
  });

  it("on 401 clears the token and redirects to login", async () => {
    setToken("jwt-expired");
    const fetchMock = vi
      .fn()
      .mockResolvedValue(jsonResponse(401, { error: "unauthorized" }));
    vi.stubGlobal("fetch", fetchMock);

    await expect(listRules()).rejects.toBeInstanceOf(ApiError);
    expect(getToken()).toBeNull();
    expect(assignMock).toHaveBeenCalledWith("/login");

    vi.unstubAllGlobals();
  });

  it("surfaces password_reset_required as a structured ApiError", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValue(
        jsonResponse(403, { error: "password_reset_required" }),
      );
    vi.stubGlobal("fetch", fetchMock);

    try {
      await login("ops", "secret");
      throw new Error("expected login to reject");
    } catch (err) {
      expect(err).toBeInstanceOf(ApiError);
      const apiErr = err as ApiError;
      expect(apiErr.status).toBe(403);
      expect(apiErr.code).toBe("password_reset_required");
    }
    // No token should be persisted on a refused login.
    expect(getToken()).toBeNull();

    vi.unstubAllGlobals();
  });

  it("completes the password change flow after reset is required", async () => {
    // Simulate the reset flow: a token is present (obtained via the reset seam)
    // and the password change succeeds, clearing the reset requirement.
    setToken("jwt-reset");
    const fetchMock = vi
      .fn()
      .mockResolvedValue(
        jsonResponse(200, { status: "password_changed" }),
      );
    vi.stubGlobal("fetch", fetchMock);

    const res = await changePassword("MyN3wPassword!!");
    expect(res.status).toBe("password_changed");

    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("/api/password");
    expect(init.method).toBe("POST");
    const headers = init.headers as Record<string, string>;
    expect(headers.Authorization).toBe("Bearer jwt-reset");
    expect(JSON.parse(init.body as string)).toEqual({
      new_password: "MyN3wPassword!!",
    });

    vi.unstubAllGlobals();
  });

  it("rejects weak passwords with a structured error", async () => {
    setToken("jwt-reset");
    const fetchMock = vi.fn().mockResolvedValue(
      jsonResponse(400, {
        error: "weak_password",
        detail: "min 12 chars, at least one letter and one digit",
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    try {
      await changePassword("short");
      throw new Error("expected rejection");
    } catch (err) {
      expect(err).toBeInstanceOf(ApiError);
      expect((err as ApiError).code).toBe("weak_password");
    }

    vi.unstubAllGlobals();
  });

  it("clearToken removes the stored token", () => {
    setToken("x");
    expect(getToken()).toBe("x");
    clearToken();
    expect(getToken()).toBeNull();
  });
});
