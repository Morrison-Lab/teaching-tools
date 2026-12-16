# Reaching Canvas from a CLI or an agent session

Institution-neutral notes on managing a Canvas LMS course from a CLI or an agent session,
kept beside the scripts in this folder.
Its student-records list is the one [`AGENTS.md`](../AGENTS.md) points to.
They lived in their own repository, `Morrison-Lab/canvas`, until 2026-12-15.

Per-institution and per-course details (Canvas host, course IDs) belong in that course's own repository, not here,
for example in a `CANVAS.md` there.

## Three ways in, in order of preference

1. **Personal access token** (Canvas: Account -> Settings -> Approved Integrations -> New Access Token).
   Canvas shows it only once.
   Works with any client.
   Some institutions disable user-generated tokens, in which case the **New Access Token** button is absent or greyed out,
   and only a Canvas admin can issue one.

   To rotate a token, get the replacement first:
   generate it yourself where the **New Access Token** button works,
   and otherwise ask a Canvas admin to issue it.
   Store it, check that it gets HTTP 200 from `GET /api/v1/users/self`,
   then revoke the old token with the trash icon on its row,
   and check that the old token now gets HTTP 401 from the same endpoint.
   Never revoke the only working token before its replacement works.
   A token's **details** dialog may have no **Regenerate Token** button,
   and seeing the token's first characters there does not mean a new token was issued.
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
- **Don't:** write to a live course without confirming first.
  Students see the change immediately.

Route 3 was verified on 2026-09-23 against a university Canvas instance, read-only:
`/api/v1/users/self` and the teacher-course listing both returned 200 through the session,
and the `_csrf_token` cookie was present.
Writes have not yet been exercised.

## canvas-cli (jjuanrivvera/canvas-cli)

Go CLI, MIT, about 80% of the documented API across 93 command groups, plus an `api` passthrough, an MCP server mode (`canvas mcp claude enable`), and a bundled agent skill.
v1.14.0 released 2026-09-18.

- Install: `brew tap jjuanrivvera/canvas-cli && brew trust jjuanrivvera/canvas-cli && brew install canvas-cli`.
  It ships as a **cask**, and Homebrew 6.x's tap-trust gate refuses anything from a third-party tap until `brew trust` has run.
  Installing 1.14.0 prints `Warning: Calling postflight is deprecated!` from the tap's cask file (observed 2026-09-23).
  The install still completes, and `canvas version` runs.
- Auth precedence: `CANVAS_URL` + `CANVAS_TOKEN` env vars, then a keyring token (`canvas auth token set <name> --url <host>`), then OAuth (`canvas auth login`).
  Where a repository's agent rules keep the token out of the environment, as this repository's [`AGENTS.md`](../AGENTS.md) does, use the keyring route.
- Before an agent drives it, run `canvas agent guard --host claude-code --write`: it installs a PreToolUse hook that hard-blocks irreversible commands and asks before writes.
- It cannot use route 3 above.

## Student records: never pull them

Anything in Canvas that names or identifies a student is a FERPA education record.
Do not pull it at all --- the rule forbids reading it, not only committing it.
Work only with course content: pages, modules, assignments, announcements, files, and calendar events.

Endpoints that return student records, and so are off limits:

- people: `/courses/:id/users`, `/accounts/:id/logins`, `/courses/:id/enrollments`, `/sections/:id/enrollments`,
  `/courses/:id/recent_students`, group and collaboration members, appointment-group participants;
- work and grades: anything under `.../submissions` (assignments, quizzes, polls),
  `/courses/:id/gradebook_history`, custom gradebook columns, quiz reports and statistics,
  peer-review assignments, outcome results, live-assessment results;
- activity: `/courses/:id/analytics/...`, page-view history, audit logs, `/conversations`,
  communication messages;
- discussion entries and replies, which are student-authored;
- assignment overrides and extensions, which can name the students they apply to,
  with one exception, below.

One override read is allowed: `GET /sections/:course_section_id/assignments/:assignment_id/override`,
which returns that one section's override, or a 404
([Canvas Assignments API](https://canvas.instructure.com/doc/api/assignments.html), read 2026-12-15).
A section override names a section (`course_section_id`) and never students,
and this path cannot return an ad hoc, per-student override.
Never list an assignment's overrides (`GET .../assignments/:id/overrides`) or a course's batch of them:
those return ad hoc overrides with their `student_ids`.
Use only the override's `id`, `course_section_id` and date fields.
The exception covers this one raw API call;
the `canvas-cli` `overrides` command group below stays off limits.
Ezra allowed this read on 2026-12-15 ("allow the section override read")
for [`setup_course.py`](setup_course.py),
which gives each section of a cross-listed course its own due times;
see [Morrison-Lab/teaching-tools#35](https://github.com/Morrison-Lab/teaching-tools/pull/35).
`GET /sections/:id` without `include[]` returns the section only, no roster, and needs no exception.

`include[]` parameters can fold student data into an otherwise-safe response ---
for example, `include[]=students` on a section returns its roster.
What an `include[]` value adds differs by endpoint, so read the endpoint's documentation before using one.
In `canvas-cli` the same hazard is a flag on an otherwise-safe command.
Never pass a flag that adds student data (`--include students`, `--include enrollments`)
or that scopes a request to one student (`--student-id`, `--student-ids`, `--user-id`),
as in `canvas sections list --include students` or `canvas modules list --student-id <id>`.
The same goes for `include[]`, `student_id`, and `user_id` parameters in a raw API call.

In `canvas-cli` 1.14.0, the commands that read student records are:

- whole command groups: `users`, `enrollments`, `submissions`, `grades`, `analytics`,
  `account-analytics`, `account-reports`, `audit`, `history`, `conversations`, `comm-messages`,
  `comm-channels`, `observees`, `temporary-enrollment-pairings`, `eportfolios`, `course-extensions`,
  `peer-reviews`, `overrides`, `account-logins`;
- subcommands: `quizzes submissions`, `quizzes reports`, `quizzes statistics`, `quizzes extensions`,
  `discussions entries`, `discussions entry-list`, `discussions replies`, `discussions view`,
  `groups members`, `groups memberships`, `groups users`, `groups activity-stream`,
  `polls submissions`, `outcomes results`, `collaborations members`, `quizzes assignment-overrides`,
  `live-assessments results`, `appointment-groups users`, `groups assignment-override`;
- `canvas mcp`, whose server mode exposes all of the above as tools.

This list reflects 1.14.0; re-check it against `canvas --help` after an upgrade.

`canvas agent guard` gates writes, not reads, so it does not enforce this.
A course repo can back the rule with a Claude Code `permissions.deny` entry per command, such as `Bash(canvas submissions:*)`,
one for each command in the list above.
That is a backstop only.
Denying `canvas mcp` stops starting the server from Bash,
but not a server already registered with an MCP host (`canvas mcp claude enable`), whose tools are called directly;
do not register it for a course.
Each entry matches a command only when it starts with that literal prefix,
so a global flag placed before the subcommand (`canvas --output json users list`) is not caught,
nor is a student-data or student-scoping flag on a command the list does not name,
and neither is the browser-session route, `canvas api`, or another agent.

## License

This file is licensed under [Creative Commons Attribution 4.0 International (CC BY 4.0)](https://creativecommons.org/licenses/by/4.0/).
The license covers this notes file only, not the scripts in this repository.
