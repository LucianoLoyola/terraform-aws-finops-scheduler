// Single source of truth for the app version shown in the UI. Injected at build
// time from package.json via Vite `define` (see vite.config.ts), with a safe
// fallback for tests / dev where the define may be absent.
declare const __APP_VERSION__: string | undefined;

export const APP_VERSION: string =
  typeof __APP_VERSION__ === "string" && __APP_VERSION__.length > 0
    ? __APP_VERSION__
    : "0.0.0-dev";

// Short human-readable summary of the most recent changes, shown on the Home
// page. Keep this to a few concise bullets and update it alongside releases.
export const RECENT_CHANGES: string[] = [
  "EC2 start/stop scheduling with flexible presets and custom cron.",
  "Manual start/stop by tag selector, with per-instance history.",
  "Private UI with token-based auth and forced first-login password reset.",
];
