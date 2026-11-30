// Thin fetch wrapper around the AWS-FinOps-Scheduler REST API.
//
// Responsibilities:
//  - Attach `Authorization: Bearer <jwt>` from localStorage on every request
//    except the login call.
//  - Parse JSON responses and surface structured API errors.
//  - On a 401, clear the stored token and redirect to the login page.

const TOKEN_KEY = "finops.jwt";
const LOGIN_PATH = "/login";

// ---------------------------------------------------------------------------
// Domain types (mirror of the backend REST contract)
// ---------------------------------------------------------------------------

export type Action = "start" | "stop";
export type ScheduleType = "preset" | "cron";
export type Preset =
  | "everyday"
  | "weekdays"
  | "days_of_week"
  | "days_of_month";

export type TagSelector = Record<string, string>;

export interface Rule {
  rule_id: string;
  name: string;
  action: Action;
  tag_selector: TagSelector;
  schedule_type: ScheduleType;
  preset: Preset | null;
  days: Array<string | number>;
  time: string; // "HH:MM"
  timezone: string; // IANA
  exceptions: string[]; // ["YYYY-MM-DD", ...]
  cron_expr: string | null;
  enabled: boolean;
  scheduler_name?: string;
  created_at?: string;
  updated_at?: string;
}

// Payload shape accepted by POST/PUT /api/rules (no server-managed fields).
export interface RulePayload {
  name: string;
  action: Action;
  tag_selector: TagSelector;
  schedule_type: ScheduleType;
  preset: Preset | null;
  days: Array<string | number>;
  time: string;
  timezone: string;
  exceptions: string[];
  cron_expr: string | null;
  enabled: boolean;
}

export interface InstanceSummary {
  instance_id: string;
  state: string;
  name?: string;
  instance_type?: string;
  tags: Record<string, string>;
}

export type InstanceResult =
  | "started"
  | "stopped"
  | "failed"
  | "skipped"
  | "none";

export interface InstanceOutcome {
  instance_id: string;
  result: InstanceResult;
  error?: string;
}

export interface HistoryEvent {
  event_id: string;
  timestamp: string;
  trigger: "manual" | "scheduled";
  action: Action;
  instances: InstanceOutcome[];
  actor: string;
  rule_id?: string;
}

// A successful login returns a session token. A login refused because the
// operator must first change their password (must_reset) returns a
// limited-scope reset token instead, carried on `reset_token`. Exactly one of
// `token` / `reset_token` is present.
export interface LoginResponse {
  token?: string;
  expires_in: number;
  // Present (with token absent) when the backend requires a password reset:
  // { error: "password_reset_required", reset_token, expires_in }.
  reset_token?: string;
  reset_required?: boolean;
  error?: string;
}

export interface CreateRuleResponse {
  rule_id: string;
  scheduler_name: string;
}

export interface ManualActionResponse {
  status: "ok" | "no_instances_matched";
  affected: InstanceOutcome[];
}

// ---------------------------------------------------------------------------
// Error handling
// ---------------------------------------------------------------------------

// Structured error thrown for any non-2xx response. `body` carries the parsed
// JSON error payload (e.g. { error, field, detail, retry_after }).
export class ApiError extends Error {
  status: number;
  body: Record<string, unknown>;

  constructor(status: number, body: Record<string, unknown>) {
    const code =
      typeof body?.error === "string" ? (body.error as string) : "api_error";
    super(code);
    this.name = "ApiError";
    this.status = status;
    this.body = body ?? {};
  }

  get code(): string {
    return typeof this.body.error === "string"
      ? (this.body.error as string)
      : "api_error";
  }
}

// ---------------------------------------------------------------------------
// Token storage
// ---------------------------------------------------------------------------

export function getToken(): string | null {
  return localStorage.getItem(TOKEN_KEY);
}

export function setToken(token: string): void {
  localStorage.setItem(TOKEN_KEY, token);
}

export function clearToken(): void {
  localStorage.removeItem(TOKEN_KEY);
}

// Decode a JWT payload without verifying the signature (the backend verifies it
// on every request). Used only to check the local `exp` so an obviously-expired
// session sends the user back to login instead of into a protected page.
function decodeJwtPayload(token: string): Record<string, unknown> | null {
  const parts = token.split(".");
  if (parts.length !== 3) {
    return null;
  }
  try {
    const base64 = parts[1].replace(/-/g, "+").replace(/_/g, "/");
    const json = atob(base64);
    return JSON.parse(json) as Record<string, unknown>;
  } catch {
    return null;
  }
}

export function isAuthenticated(): boolean {
  const token = getToken();
  if (!token) {
    return false;
  }
  // Treat a missing/expired `exp` as unauthenticated so protected routes always
  // fall back to the login screen when the session is not usable.
  const payload = decodeJwtPayload(token);
  const exp = payload && typeof payload.exp === "number" ? payload.exp : null;
  if (exp === null) {
    // Not a decodable JWT — drop it and require a fresh login.
    clearToken();
    return false;
  }
  if (exp * 1000 <= Date.now()) {
    clearToken();
    return false;
  }
  return true;
}

function redirectToLogin(): void {
  if (
    typeof window !== "undefined" &&
    window.location &&
    window.location.pathname !== LOGIN_PATH
  ) {
    window.location.assign(LOGIN_PATH);
  }
}

// ---------------------------------------------------------------------------
// Core request helper
// ---------------------------------------------------------------------------

interface RequestOptions {
  method?: string;
  body?: unknown;
  // Login is the only unauthenticated call.
  auth?: boolean;
  // Explicit bearer token to use for this call, overriding the stored session
  // token. Used by the password-reset flow to present the limited-scope reset
  // token minted by login.
  token?: string;
  // When true, a 401 does not clear the stored token or trigger the global
  // redirect-to-login. Used during the reset flow, which runs on the login
  // page and manages its own error state.
  suppressAuthRedirect?: boolean;
}

async function request<T>(path: string, opts: RequestOptions = {}): Promise<T> {
  const {
    method = "GET",
    body,
    auth = true,
    token: explicitToken,
    suppressAuthRedirect = false,
  } = opts;

  const headers: Record<string, string> = {};
  if (body !== undefined) {
    headers["Content-Type"] = "application/json";
  }
  if (auth) {
    const token = explicitToken ?? getToken();
    if (token) {
      headers["Authorization"] = `Bearer ${token}`;
    }
  }

  const res = await fetch(`/api${path}`, {
    method,
    headers,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });

  // A 401 normally means the session is invalid/expired: drop the token and
  // bounce to login. During the reset flow (suppressAuthRedirect) we skip both
  // so a rejected reset attempt does not wipe state or navigate away; the
  // caller handles the error. We still throw so callers can stop their flow.
  if (res.status === 401) {
    if (!suppressAuthRedirect) {
      clearToken();
      redirectToLogin();
    }
    const parsed = await safeJson(res);
    throw new ApiError(401, parsed);
  }

  if (res.status === 204) {
    return undefined as T;
  }

  const data = await safeJson(res);

  if (!res.ok) {
    throw new ApiError(res.status, data);
  }

  return data as T;
}

async function safeJson(res: Response): Promise<Record<string, unknown>> {
  const text = await res.text();
  if (!text) {
    return {};
  }
  try {
    return JSON.parse(text) as Record<string, unknown>;
  } catch {
    return { error: "invalid_json", raw: text };
  }
}

// ---------------------------------------------------------------------------
// API functions
// ---------------------------------------------------------------------------

export async function login(
  username: string,
  password: string,
): Promise<LoginResponse> {
  try {
    return await request<LoginResponse>("/login", {
      method: "POST",
      body: { username, password },
      auth: false,
    });
  } catch (err) {
    // A login refused for a required password reset (403
    // password_reset_required) is not a hard failure: the backend hands back a
    // limited-scope reset token in the body so the caller can drive the
    // mandatory first password change. Surface it as a resolved
    // LoginResponse (reset_required=true) rather than throwing.
    if (
      err instanceof ApiError &&
      err.status === 403 &&
      err.code === "password_reset_required"
    ) {
      const resetToken =
        typeof err.body.reset_token === "string"
          ? (err.body.reset_token as string)
          : undefined;
      const expiresIn =
        typeof err.body.expires_in === "number"
          ? (err.body.expires_in as number)
          : 0;
      return {
        reset_required: true,
        reset_token: resetToken,
        expires_in: expiresIn,
        error: "password_reset_required",
      };
    }
    throw err;
  }
}

// Change the password. During the bootstrap reset flow the caller passes the
// limited-scope reset token returned by login(); otherwise the stored session
// token is used. ``suppressAuthRedirect`` keeps a rejected reset attempt from
// wiping the session or redirecting away from the login page.
export function changePassword(
  newPassword: string,
  resetToken?: string,
): Promise<{ status: string }> {
  return request<{ status: string }>("/password", {
    method: "POST",
    body: { new_password: newPassword },
    token: resetToken,
    suppressAuthRedirect: resetToken !== undefined,
  });
}

export async function listRules(): Promise<Rule[]> {
  const data = await request<{ rules: Rule[] }>("/rules");
  return data.rules ?? [];
}

export function getRule(ruleId: string): Promise<{ rule: Rule }> {
  return request<{ rule: Rule }>(`/rules/${encodeURIComponent(ruleId)}`);
}

export function createRule(payload: RulePayload): Promise<CreateRuleResponse> {
  return request<CreateRuleResponse>("/rules", {
    method: "POST",
    body: payload,
  });
}

export function updateRule(
  ruleId: string,
  payload: RulePayload,
): Promise<CreateRuleResponse> {
  return request<CreateRuleResponse>(
    `/rules/${encodeURIComponent(ruleId)}`,
    { method: "PUT", body: payload },
  );
}

export function deleteRule(ruleId: string): Promise<void> {
  return request<void>(`/rules/${encodeURIComponent(ruleId)}`, {
    method: "DELETE",
  });
}

export async function listInstances(): Promise<InstanceSummary[]> {
  const data = await request<{ instances: InstanceSummary[] }>("/instances");
  return data.instances ?? [];
}

export async function listHistory(): Promise<HistoryEvent[]> {
  const data = await request<{ events: HistoryEvent[] }>("/history");
  return data.events ?? [];
}

export function manualAction(
  action: Action,
  tagSelector: TagSelector,
): Promise<ManualActionResponse> {
  return request<ManualActionResponse>("/actions", {
    method: "POST",
    body: { action, tag_selector: tagSelector },
  });
}
