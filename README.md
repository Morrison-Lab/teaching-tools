# teaching-tools

Scripts for running a course: they set up and update a Canvas course from files kept in the course's own repository.

This is Morrison-Lab's fork of [kamdh/teaching-tools](https://github.com/kamdh/teaching-tools).
The upstream repository has none of the lab's scripts in [`canvas/`](canvas), and [`NOTICE.md`](NOTICE.md) says which files came from it.

## Student records

Anything that names or identifies a student is a FERPA education record.
The four scripts in `canvas/` listed below read and write course content only.
[`AGENTS.md`](AGENTS.md) has the rules for AI agents, and [`canvas/README.md`](canvas/README.md) lists the Canvas endpoints that return student records.
[`canvas/_common.py`](canvas/_common.py), which those four scripts use, enforces them: a request outside its list of course-content endpoints stops the script before anything is sent.

## Scripts

| Script | What it does | What it reads |
| --- | --- | --- |
| [`canvas/setup_course.py`](canvas/setup_course.py) | Sets up course settings, pages, assignment groups, assignments and modules | A setup YAML file |
| [`canvas/sync_assignments.py`](canvas/sync_assignments.py) | Creates and updates assignments, and uploads handouts and answer keys | A `canvas.yml` and the `canvas:` front matter of the homework files |
| [`canvas/sync_calendar.py`](canvas/sync_calendar.py) | Creates and updates calendar events | A calendar-events YAML file |
| [`canvas/upload_module_files.py`](canvas/upload_module_files.py) | Uploads files and adds each to a module, unpublished | The files named on the command line |
| [`studentwork.py`](studentwork.py) | Downloads example submissions; **the instructor only, by hand** | Student submissions |

The input files belong in the course's repository, never here.
Each script's `--help` and the text at its top describe its file format.
[`canvas/course_dates.py`](canvas/course_dates.py) lets any of the YAML files take its dates from one keyed calendar.

Three older scripts from upstream are kept as examples and are not maintained:
`canvas/canvas_recon.py`, `canvas/make_labs.py` and `canvas/generate_exercise_assignments.py`.
They do not use the guard and have no dry run: once their settings are filled in, `make_labs.py` publishes eight assignments as soon as it runs.
`setup_course.py` does the work of the last two.

## Install

With [uv](https://docs.astral.sh/uv/) there is nothing to install: `uv run` reads each script's own dependency list.
Otherwise:

```bash
python3 -m pip install -r requirements.txt
```

## The Canvas token

Create a token in Canvas (Account, Settings, New Access Token) and store it under the name `canvas-token`:

- macOS: in the login keychain, with `security add-generic-password -s canvas-token -a canvas -w`, which asks for the token.
- Linux: in the desktop keyring, with `keyring set canvas-token canvas`, which also asks for it.

The scripts read it from there and never print it.
If the environment variable `CANVAS_TOKEN` is set, they use that instead.
`--keychain-service` names a different item.

## Example: update a course's assignments

In the course's repository, `canvas.yml` (with a made-up course ID):

```yaml
url: https://yourschool.instructure.com
course_id: 1234567
timezone: America/Los_Angeles
files:
  - homework/hw*.qmd
defaults:
  assignment_group: Homework
  submission_types: [online_upload]
```

and at the top of `homework/hw1.qmd`:

```yaml
---
title: "Homework 1"
canvas:
  due_at: 2027-01-15T22:00
  points_possible: 20
---
```

Then, first without `--apply`, which only prints what would change:

```bash
uv run canvas/sync_assignments.py path/to/canvas.yml
uv run canvas/sync_assignments.py path/to/canvas.yml --apply
```

Without `--apply`, none of the four scripts can write to Canvas.
Students see a change to a live course at once, so read the dry run first.

## Tests

```bash
python3 -m pytest canvas/tests tests
```

They use a stand-in for Canvas and make no network calls.
