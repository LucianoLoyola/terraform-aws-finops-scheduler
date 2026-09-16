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

export interface LoginResponse {
  token: string;
  expires_in: number;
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

export function isAuthenticated(): boolean {
  return getToken() !== null;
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
}

async function request<T>(path: string, opts: RequestOptions = {}): Promise<T> {
  const { method = "GET", body, auth = true } = opts;

  const headers: Record<string, string> = {};
  if (body !== undefined) {
    headers["Content-Type"] = "application/json";
  }
  if (auth) {
    const token = getToken();
    if (token) {
      headers["Authorization"] = `Bearer ${token}`;
    }
  }

  const res = await fetch(`/api${path}`, {
    method,
    headers,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });

  // A 401 means the session is invalid/expired: drop the token and bounce to
  // login. We still throw so callers can stop their own flow.
  if (res.status === 401) {
    clearToken();
    redirectToLogin();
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

export function login(
  username: string,
  password: string,
): Promise<LoginResponse> {
  return request<LoginResponse>("/login", {
    method: "POST",
    body: { username, password },
    auth: false,
  });
}

export function changePassword(
  newPassword: string,
): Promise<{ status: string }> {
  return request<{ status: string }>("/password", {
    method: "POST",
    body: { new_password: newPassword },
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
