# canvas

Institution-neutral notes and tooling for managing a Canvas LMS course from a CLI or an agent session.

This repository is private.
Per-institution and per-course details (Canvas host, course IDs) belong in that course's own repository, not here ---
for example, `Morrison-Lab/mlg`'s `CANVAS.md`.

## Three ways in, in order of preference

1. **Personal access token** (Canvas: Account -> Settings -> Approved Integrations -> New Access Token; shown once).
   Works with any client.
   Some institutions disable user-generated tokens, in which case the button is absent.
2. **OAuth via an admin-issued developer key.**
   Needs a Canvas admin to create the key (redirect URI `http://localhost:8080/callback` for `canvas-cli`), after which no personal token is needed.
3. **The instructor's logged-in browser session**, when neither of the above is available.
   Canvas accepts the session cookie for same-origin requests, so `fetch('/api/v1/...')` from a tab on the Canvas host works with no token at all ---
   for example through Claude in Chrome's JavaScript tool.
   Reads need nothing more.
   Writes (`POST`/`PUT`/`DELETE`) also need an `X-CSRF-Token` header set to `decodeURIComponent` of the `_csrf_token` cookie.
   It works only while the browser is open and logged in, so it cannot run unattended or in CI.

- **Do:** try route 3 from the user's existing browser session before telling them the API is unreachable without a token.
- **Do:** find the course ID with `GET /api/v1/courses?enrollment_type=teacher`, and record it in the course repo.
- **Don't:** copy the session cookie out of the browser into a CLI, env var, or file --- that is handling a credential.
- **Don't:** write to a live course without confirming first; students see the change immediately.

(Verified 2026-09-23 against a university Canvas instance, read-only: `/api/v1/users/self` and the teacher-course listing both returned 200 through the session; `_csrf_token` cookie present. Writes not yet exercised.)

## canvas-cli (jjuanrivvera/canvas-cli)

Go CLI, MIT, about 80% of the documented API across 93 command groups, plus an `api` passthrough, an MCP server mode (`canvas mcp claude enable`), and a bundled agent skill.
v1.14.0 released 2026-09-18.

- Install: `brew tap jjuanrivvera/canvas-cli && brew trust jjuanrivvera/canvas-cli && brew install canvas-cli`.
  It ships as a **cask**, and Homebrew 6.x's tap-trust gate refuses anything from a third-party tap until `brew trust` has run.
  Installing 1.14.0 prints `Warning: Calling postflight is deprecated!` from the tap's cask file (observed 2026-09-23); the install still completes and `canvas version` runs.
- Auth precedence: `CANVAS_URL` + `CANVAS_TOKEN` env vars, then a keyring token (`canvas auth token set <name> --url <host>`), then OAuth (`canvas auth login`).
- Before an agent drives it, run `canvas agent guard --host claude-code --write`: it installs a PreToolUse hook that hard-blocks irreversible commands and asks before writes.
- It cannot use route 3 above.

## Student records

Anything pulled from Canvas that names or identifies a student --- rosters, submissions, grades --- is a FERPA education record.
Keep it out of every repository, this one included.
