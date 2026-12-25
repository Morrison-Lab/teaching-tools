# Agent rules for teaching-tools

These rules apply to every AI agent working in this repository.

## Student records (FERPA)

Anything that names or identifies a student is a FERPA education record.
No LLM account we use is approved for that data.

- Never run a script that reads student submissions, grades, rosters,
  enrollments, quiz responses or messages.
  Today that means [`studentwork.py`](studentwork.py).
  Only the instructor runs it, by hand.
  It refuses to start under Claude Code or without a terminal, and to save inside a git repository
  ([`studentwork_args.py`](studentwork_args.py), which is safe to import and test).
  Those checks and the deny rules in `.claude/settings.json` are a backstop:
  another agent may pass them, and is still forbidden to run it.
- Never read the output of such a script, or open the files it downloads.
- A new script that reads student records starts with a comment saying so,
  as `studentwork.py` does, and is added to the list above.
- Scripts agents may run touch course content only:
  assignments, assignment groups, pages, modules, announcements, files and calendar events.
  Never pass an `include[]` value, a `student_id` or a `user_id`,
  which can fold student data into an otherwise safe response.
  [`canvas/README.md`](canvas/README.md) lists the endpoints this rules out,
  and the one override read that is allowed.
- Never run `canvas/canvas_recon.py`, `canvas/make_labs.py` or `canvas/generate_exercise_assignments.py`.
  They are upstream's, with no dry run and no guard.
  The last two publish assignments as soon as they run.
- Reach Canvas only through `connect()` in [`canvas/_common.py`](canvas/_common.py).
  Its client refuses any endpoint that is not on its list of course-content endpoints,
  and any write without `--apply`.
  Before adding an endpoint to that list, check in the Canvas API documentation
  that its response names no student.

## Canvas writes

Students see a change to the live course the moment it lands.
Run [`canvas/sync_assignments.py`](canvas/sync_assignments.py),
[`canvas/sync_calendar.py`](canvas/sync_calendar.py)
and [`canvas/setup_course.py`](canvas/setup_course.py) as a dry run first,
and add `--apply` only after the instructor approves that run.

## Canvas token

The instructor's token lives in their Mac keychain or Linux keyring, as item `canvas-token`.
Scripts read it themselves, on either system.
Never print it, copy it into a file or an environment, or ask for it in chat.

## Nothing course-specific here

This repository is public.
Course, assignment and file IDs, and details of an assessment, go in the course's own repository.
The one note in `canvas/notes/` predates this rule and is to move
([#25](https://github.com/Morrison-Lab/teaching-tools/issues/25)).
