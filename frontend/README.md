# AWS-FinOps-Scheduler — Frontend SPA

React + Vite + TypeScript single-page app for the AWS-FinOps-Scheduler. It is
built into the backend's `static/` directory so the Lambda serves the SPA
directly (with SPA-route fallback to `index.html`).

## Requirements

- Node.js **>= 20** (use `nvm use 20`)

## Commands

```bash
npm install --legacy-peer-deps   # install pinned dependencies (see note)
# or, on npm >= 11:
npm install
npm run build     # type-check + bundle into ../backend/static
npm test          # run Vitest unit tests once
npm run test:watch  # watch mode
npm run dev       # local dev server (Vite)
npm run preview   # preview a production build
```

`npm run build` emits the production bundle to `../backend/static`
(`vite.config.ts` → `build.outDir`). The bundle (`index.html` and the hashed
`assets/` directory) is a reproducible build artifact and is gitignored; a
`.gitkeep` keeps the directory tracked. Run `npm run build` to regenerate it.

### Install note

`npm install` on npm 10.x can crash resolving the deep optional peer tree of
the test tooling (`TypeError: Cannot read properties of null (reading
'edgesOut')`). Use `npm install --legacy-peer-deps` on npm 10.x; npm 11+
resolves cleanly.

## Pages

- **Login** — authentication with handling for invalid credentials, rate
  limiting (`too_many_attempts`), and the forced password-reset flow
  (`password_reset_required`).
- **Instances** — EC2 inventory with state and tags, plus manual start/stop by
  tag selector.
- **Rules** — list / create / edit / delete scheduling rules using the
  `ScheduleBuilder`.
- **History** — recent execution events, most-recent-first.

Routes are protected: without a stored token the app redirects to `/login`. A
`401` response from the API clears the token and redirects to login.

## API client

`src/api/client.ts` is a thin `fetch` wrapper that:

- attaches `Authorization: Bearer <jwt>` from `localStorage` on every call
  except login,
- parses JSON and raises a structured `ApiError`,
- clears the token and redirects to `/login` on a `401`.

## Pinned dependency versions

All versions are pinned exactly (no `^`/`~`) to the latest stable that works on
Node 20.

### Deviations from the original spec

- **jsdom** pinned to `26.1.0` instead of `30.0.1`. jsdom 27+ pull `undici@8`,
  which calls `webidl.util.markAsUncloneable` — a function only present in
  Node 22+. Under Node 20 the Vitest worker crashes on import. jsdom `26.1.0`
  has no `undici` dependency and supports Node `>= 18`, so it is the newest
  jsdom that runs the test suite green on Node 20.
- **@testing-library/dom** `10.4.2` added explicitly. It is a peer dependency
  of `@testing-library/react` and is not auto-installed under
  `--legacy-peer-deps`; the test utilities (`screen`, queries) require it.

### dependencies

| Package | Version |
| --- | --- |
| react | 19.3.0 |
| react-dom | 19.3.0 |
| react-router-dom | 7.18.4 |

### devDependencies

| Package | Version |
| --- | --- |
| vite | 8.3.0 |
| @vitejs/plugin-react | 6.1.1 |
| typescript | 7.0.2 |
| vitest | 5.0.1 |
| @vitest/coverage-v8 | 5.0.1 |
| @testing-library/react | 16.3.3 |
| @testing-library/dom | 10.4.2 |
| @testing-library/jest-dom | 7.0.1 |
| @testing-library/user-event | 14.6.7 |
| jsdom | 26.1.0 |
| @types/react | 19.3.0 |
| @types/react-dom | 19.3.0 |
