# Reaching Canvas from a CLI or an agent session

Institution-neutral notes on managing a Canvas LMS course from a CLI or an agent session,
kept beside the scripts in this folder.
Its student-records list is the one [`AGENTS.md`](../AGENTS.md) points to.
They lived in their own repository, `Morrison-Lab/canvas`, until 2026-12-15.

Per-institution and per-course details (Canvas host, course IDs) belong in that course's own repository, not here,
for example in a `CANVAS.md` there.

## Two ways in, in order of preference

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

Never use the instructor's logged-in browser session, for example through Claude in Chrome.
Canvas does accept its cookie for API calls, so this looks like a way in when no token works,
but it carries the instructor's full access, student records included, with nothing to refuse a request.
Ezra ruled it out on 2026-10-22: "Never use Chrome or Claude in Chrome".

- **Do:** find the course ID with `GET /api/v1/courses?enrollment_type=teacher`, and record it in the course repo.
- **Don't:** copy the session cookie out of the browser into a CLI, env var, or file --- that is handling a credential.
- **Don't:** write to a live course without confirming first.
  Students see the change immediately.

The scripts in this folder use the first way.
Those the [main README](../README.md#scripts) lists read the token from the macOS keychain or the Linux keyring, as it [describes](../README.md#the-canvas-token).

## Reviewing and applying course setup

Run `setup_course.py` without `--apply` first. Updates show the old and new
values of each explicitly changed field. After the instructor approves that
plan, `--apply` prints the path to a JSON file with the previous values for
all selected courses, before writing to Canvas. Keep that file private (and
move it from the system temporary directory if you need to retain it).
Entries identify the course and planned operation, with Canvas IDs (or a page
URL) for updates; a null `old` means the object did not exist before the run.
An assignment's previous group is its Canvas group ID. A grading-type change
also saves the previous points and submission types, which Canvas may reset
implicitly. The file is a record of planned changes, not a complete rollback:
creating an object or publishing a page may have other effects.

After applying each course, the script reads it again and builds a fresh plan.
It reports success only when that plan is empty except for `extra` items.
If Canvas changed other settings or did not accept a change, the remaining
plan is printed and the command exits with an error. Review it rather than
automatically applying it again.

## canvas-cli (jjuanrivvera/canvas-cli)

Go CLI, MIT, about 80% of the documented API across 93 command groups, plus an `api` passthrough, an MCP server mode (`canvas mcp claude enable`), and a bundled agent skill.
Its commands were last read at v1.15.12 (released 2026-12-19).

- Install: `brew tap jjuanrivvera/canvas-cli && brew trust jjuanrivvera/canvas-cli && brew install canvas-cli`.
  It ships as a **cask**, and Homebrew 6.x's tap-trust gate refuses anything from a third-party tap until `brew trust` has run.
  Installing 1.14.0 prints `Warning: Calling postflight is deprecated!` from the tap's cask file (observed 2026-09-23).
  The install still completes, and `canvas version` runs.
- Auth precedence: `CANVAS_URL` + `CANVAS_TOKEN` env vars, then a keyring token (`canvas auth token set <name> --url <host>`), then OAuth (`canvas auth login`).
  Where a repository's agent rules keep the token out of the environment, as this repository's [`AGENTS.md`](../AGENTS.md) does, use the keyring route.
- Before an agent drives it, run `canvas agent guard --host claude-code --write`: it installs a PreToolUse hook that hard-blocks irreversible commands and asks before writes.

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

### canvas-cli commands

[`student_records.csv`](student_records.csv) lists the `canvas-cli` commands and flags that read student records, and what each exposes.
Never run a command it lists, under any of its aliases (`canvas quiz sub` is `canvas quizzes submissions`).
The list was read against version 1.15.12 on 2026-12-24, from the program's help text and source.

`canvas agent guard` gates writes, not reads, so it does not enforce this.
A repository with Canvas access can have Claude Code refuse the listed commands, through `permissions.deny` in its `.claude/settings.json`:

```sh
python3 canvas/deny_list.py ../mlg/.claude/settings.json          # lists the missing rules, and fails if there are any
python3 canvas/deny_list.py ../mlg/.claude/settings.json --write  # adds them
```

The rules also refuse a flag before the last word of a command, as in `canvas --output json courses list` or `canvas quizzes --help`,
because it would get past the others.
Put flags last, and ask for help with `canvas help quizzes`.
A few harmless uses are refused too, such as `--include total_students`.

They are a backstop only.
They do not cover `canvas api`, a script or `sh -c` that calls `canvas`, its full path, or another agent.
Nor do they cover calendar events, which are course content unless the course uses appointment groups:
then an event can name the students who signed up, so do not read them.
Denying `canvas mcp` stops starting the server from Bash,
but not a server already registered with an MCP host (`canvas mcp claude enable`), whose tools are called directly;
do not register it for a course.

Every Monday, [`check-canvas-cli.yml`](../.github/workflows/check-canvas-cli.yml) compares the newest release's commands, aliases and flags
with [`canvas_cli/commands.txt`](canvas_cli/commands.txt), and fails if they differ.
Then, before upgrading:

1. Read the help text of what changed, and the values `--include` takes, which the comparison does not see.
   Never run a command on a real course to see what it returns.
2. Add each new command or flag that exposes student records to `student_records.csv`.
3. Update `commands.txt`, and the version and date above:
   `cd canvas/canvas_cli && go get github.com/jjuanrivvera/canvas-cli@latest && go mod tidy && go run . > commands.txt`.
   Do not commit the changes to `go.mod`, or `go.sum`.
4. Run `deny_list.py --write` on each repository with Canvas access.

## License

This file is licensed under [Creative Commons Attribution 4.0 International (CC BY 4.0)](https://creativecommons.org/licenses/by/4.0/).
The license covers this notes file only, not the scripts in this repository.
