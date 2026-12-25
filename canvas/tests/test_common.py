"""Tests for _common.py, and of each script's main() through its guarded client.

No network. Run: python3 -m pytest canvas/tests/test_common.py
"""

import sys
import types
from pathlib import Path
from unittest import mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _common  # noqa: E402
import setup_course  # noqa: E402
import sync_assignments  # noqa: E402
import sync_calendar  # noqa: E402
import upload_module_files  # noqa: E402
from fake_canvas import HOST, FakeCanvas, patched  # noqa: E402

# ---------------------------------------------------------------- the guard

STUDENT_RECORDS = [
    "courses/1/users", "courses/1/enrollments", "sections/7/enrollments",
    "courses/1/recent_students", "courses/1/students/submissions",
    "courses/1/assignments/2/submissions", "courses/1/assignments/2/submissions/3",
    "courses/1/gradebook_history/feed", "courses/1/analytics/users/3/activity",
    "courses/1/quizzes/4/submissions", "courses/1/quizzes/4/statistics",
    "courses/1/outcome_results", "courses/1/custom_gradebook_columns/1/data",
    "courses/1/discussion_topics/4/view", "courses/1/pages/home/revisions",
    "courses/1/sections", "conversations", "users/self", "users/3/page_views",
    "courses/1/assignments/2/peer_reviews",
    "courses/1/assignments/2/overrides", "courses/1/assignments/2/overrides/3",
]


@pytest.mark.parametrize("path", STUDENT_RECORDS)
def test_student_records_are_refused(path):
    with pytest.raises(_common.RefusedRequest):
        _common.check_request("GET", path, write=True)


@pytest.mark.parametrize("path, params", [
    ("courses/1", [("include[]", "total_scores")]),
    ("sections/7", [("include[]", "students")]),
    ("courses/1/assignments", [("include[]", "submission")]),
    ("courses/1/modules", [("student_id", 3)]),
    ("calendar_events", [("user_id", 3), ("context_codes[]", "course_1")]),
    ("calendar_events", [("context_codes[]", "user_3")]),
    ("calendar_events", [("context_codes[]", "course_1"), ("context_codes[]", "group_3")]),
    ("calendar_events", []),
    ("courses/1/modules", [("module[observed_user_id]", 3)]),
    ("courses/1/assignments?include[]=submission&page=2", []),
    ("courses/1/assignments?as_user_id=3", []),
])
def test_parameters_that_add_student_data_are_refused(path, params):
    with pytest.raises(_common.RefusedRequest):
        _common.check_request("GET", path, params)


def test_an_override_naming_students_is_refused():
    with pytest.raises(_common.RefusedRequest, match="can name a student"):
        _common.check_request("POST", "courses/1/assignments/2/overrides",
                              [("assignment_override[student_ids][]", 3)], write=True)


def test_course_content_is_allowed():
    _common.check_request("GET", "courses/1", [("include[]", "syllabus_body")])
    _common.check_request("GET", "courses/1/assignments?page=2&per_page=100")
    _common.check_request("GET", "sections/7/assignments/2/override")
    _common.check_request("GET", "calendar_events", [("context_codes[]", "course_1")])
    _common.check_request("PUT", "courses/1/pages/how-to-get-help", write=True)
    # Has "students" in its name, but names none.
    _common.check_request("POST", "courses/1/assignments",
                          [("assignment[grade_group_students_individually]", True)], write=True)


@pytest.mark.parametrize("method", ["POST", "PUT", "DELETE"])
def test_a_dry_run_cannot_write(method):
    path = {"POST": "calendar_events"}.get(method, "calendar_events/3")
    with pytest.raises(_common.RefusedRequest, match="dry run"):
        _common.check_request(method, path)
    _common.check_request(method, path, write=True)


@pytest.fixture
def canvas():
    fake = FakeCanvas()
    session, token = patched(fake)
    with session, token:
        yield fake


def test_nothing_is_sent_for_a_refused_request(canvas):
    client = _common.connect(HOST, write=True)
    course = client.get_course(1)
    sent = len(canvas.calls)
    for refused in (lambda: list(course.get_users()),
                    lambda: list(course.get_enrollments()),
                    lambda: client.get_current_user(),
                    lambda: client.graphql("query { me }")):
        with pytest.raises(_common.RefusedRequest):
            refused()
    assert len(canvas.calls) == sent


# ---------------------------------------------------------------- every script, end to end

ASSIGNMENTS = {
    "canvas.yml": f"""
url: {HOST}
course_id: 1
timezone: America/Los_Angeles
files: ["hw*.qmd"]
attachments_folder: Homework
defaults: {{assignment_group: Homework, attachments: ["{{stem}}.pdf"]}}
""",
    "hw1.qmd": """---
title: Homework 1
canvas:
  due_at: 2027-01-15T22:00
  lock_at: 2027-01-16T22:00
  solution: key/{stem}.pdf
---
""",
    "hw1.pdf": "", "key/hw1.pdf": "", "key/hw1.html": "",
}
CALENDAR = {"events.yml": f"""
url: {HOST}
course_id: 1
events:
  - {{key: midterm, title: Midterm, date: 2027-01-29, time: "12:00-13:00"}}
"""}
SETUP = {"setup.yml": f"""
url: {HOST}
courses:
  - id: 1
    sections:
      - {{id: 71, name: A, vars: {{end: "11:50"}}}}
      - {{id: 72, name: B, vars: {{end: "09:50"}}}}
    vars: {{end: "11:50"}}
settings: {{default_view: wiki, syllabus_body: "<p>Hello</p>"}}
front_page: {{title: Home, body: "<p>Hi</p>"}}
assignment_groups:
  - {{name: Exams, weight: 100, rules: {{drop_lowest: 1}}}}
assignments:
  - {{name: Midterm, group: Exams, points_possible: 10, due_at: "2027-01-29T{{{{end}}}}"}}
modules:
  - name: Week 1
    items:
      - {{type: SubHeader, title: Readings}}
      - {{type: ExternalUrl, title: Sets, url: "https://example.org"}}
      - {{type: Assignment, title: Midterm}}
      - {{type: Page, title: Home}}
"""}


def assignments_args(folder):
    return sync_assignments.main, [str(folder / "canvas.yml")]


def calendar_args(folder):
    return sync_calendar.main, [str(folder / "events.yml")]


def setup_args(folder):
    return setup_course.main, [str(folder / "setup.yml")]


def upload_args(folder):
    return upload_module_files.main, [HOST, "1", "9", "Exams", str(folder / "sheet.pdf")]


SCRIPTS = pytest.mark.parametrize("files, script, creates", [
    (ASSIGNMENTS, assignments_args, "courses/1/assignments"),
    (CALENDAR, calendar_args, "calendar_events"),
    (SETUP, setup_args, "courses/1/modules"),
    ({"sheet.pdf": ""}, upload_args, "courses/1/modules/9/items"),
], ids=["sync_assignments", "sync_calendar", "setup_course", "upload_module_files"])


def prepare(canvas, folder, files):
    for name, text in files.items():
        (folder / name).parent.mkdir(exist_ok=True)
        (folder / name).write_text(text)
    if "canvas.yml" in files:
        canvas.store["courses/1/assignment_groups"] = [{"id": 3, "name": "Homework"}]
    if "sheet.pdf" in files:
        canvas.store["courses/1/modules"] = [{"id": 9, "name": "Exams"}]


@SCRIPTS
def test_dry_run_reads_and_never_writes(canvas, tmp_path, files, script, creates):
    prepare(canvas, tmp_path, files)
    main, args = script(tmp_path)
    main(args)
    assert canvas.calls and canvas.writes() == []


@SCRIPTS
def test_apply_writes_through_the_guard(canvas, tmp_path, files, script, creates):
    """Every endpoint a full run needs is one the guard lets through."""
    prepare(canvas, tmp_path, files)
    main, args = script(tmp_path)
    main([*args, "--apply"])
    assert ("POST", creates) in [c[:2] for c in canvas.writes()]


CHANGES = {   # what a second run finds changed in each script's files
    "canvas.yml": [("assignment_group: Homework", "assignment_group: Homework, points_possible: 9")],
    "events.yml": [("title: Midterm", "title: Midterm 1"),
                   ("  - {key: midterm", "  - {key: new, title: New, date: 2027-02-01}\n  - {key: midterm")],
    "setup.yml": [('end: "09:50"', 'end: "08:50"'), ("points_possible: 10", "points_possible: 9"),
                  ("<p>Hi</p>", "<p>Bye</p>"), ("weight: 100", "weight: 90"),
                  ("name: Week 1", "name: Week 0\n  - name: Week 1"),
                  ('"https://example.org"', '"https://example.org/2"')],
}


def test_the_endpoint_list_is_what_the_scripts_use(canvas, tmp_path):
    """Two full runs of every script, the second after changes to its files, use
    every allowed endpoint and method. So an update the guard would refuse shows
    up here, and so does an allowance that nothing needs."""
    calendar = {"events.yml": CALENDAR["events.yml"]
                + "  - {key: dropped, title: Dropped, date: 2027-01-30}\n"}
    used = set()
    for number, (files, script) in enumerate([
            (ASSIGNMENTS, assignments_args), (calendar, calendar_args),
            (SETUP, setup_args), ({"sheet.pdf": ""}, upload_args)]):
        folder = tmp_path / str(number)
        folder.mkdir()
        canvas.store = FakeCanvas().store
        prepare(canvas, folder, files)
        main, args = script(folder)
        main([*args, "--apply"])
        for name, edits in CHANGES.items():
            if name in files:
                text = files[name].replace("  - {key: dropped, title: Dropped, date: 2027-01-30}\n", "")
                for old, new in edits:
                    assert old in text, old
                    text = text.replace(old, new)
                (folder / name).write_text(text)
        main([*args, "--apply", *(["--allow-delete"] if script is calendar_args else [])])
    for method, path, _ in canvas.calls:
        used |= {(method, shape) for shape, pattern, _ in _common._SHAPES if pattern.fullmatch(path)}
    allowed = {(method, shape) for shape, methods in _common.ENDPOINTS.items() for method in methods}
    assert used == allowed


@SCRIPTS
def test_a_script_that_forgets_the_dry_run_is_stopped(canvas, tmp_path, files, script, creates):
    """The client itself refuses to write without --apply, whatever the script does."""
    prepare(canvas, tmp_path, files)
    main, args = script(tmp_path)
    module = sys.modules[main.__module__]
    with mock.patch.object(module, "connect",
                           lambda url, service, write: _common.connect(url, service, write=False)):
        with pytest.raises(_common.RefusedRequest, match="dry run"):
            main([*args, "--apply"])
    assert canvas.writes() == []


# ---------------------------------------------------------------- the token


@pytest.fixture
def no_env_token(monkeypatch):
    monkeypatch.delenv("CANVAS_TOKEN", raising=False)
    monkeypatch.setattr(sys, "platform", "linux")


def fake_keyring(monkeypatch, get_credential, backend=None):
    """Stand-ins with the shape of the real package's modules."""
    fail = types.ModuleType("keyring.backends.fail")
    fail.Keyring = type("Keyring", (), {})
    backends = types.ModuleType("keyring.backends")
    backends.fail = fail
    errors = types.ModuleType("keyring.errors")
    errors.KeyringError = type("KeyringError", (Exception,), {})
    errors.KeyringLocked = type("KeyringLocked", (errors.KeyringError,), {})
    keyring = types.ModuleType("keyring")
    keyring.errors, keyring.backends, keyring.get_credential = errors, backends, get_credential
    keyring.get_keyring = lambda: fail.Keyring() if backend == "fail" else object()
    monkeypatch.setitem(sys.modules, "keyring", keyring)
    monkeypatch.setitem(sys.modules, "keyring.backends", backends)
    monkeypatch.setitem(sys.modules, "keyring.backends.fail", fail)
    monkeypatch.setitem(sys.modules, "keyring.errors", errors)
    return errors


def test_linux_reads_the_keyring(monkeypatch, no_env_token):
    asked = []

    def get_credential(service, username):
        asked.append((service, username))
        return types.SimpleNamespace(username="anyone", password="abc\n")
    fake_keyring(monkeypatch, get_credential)
    assert _common.get_token("canvas-token") == "abc"
    assert asked == [("canvas-token", None)]


def test_a_missing_item_or_locked_keyring_stops_the_run(monkeypatch, no_env_token):
    fake_keyring(monkeypatch, lambda service, username: None)
    with pytest.raises(SystemExit, match="No keyring item named 'canvas-token'"):
        _common.get_token("canvas-token")

    def locked(service, username):
        raise errors.KeyringLocked("detail from the backend")
    errors = fake_keyring(monkeypatch, locked)
    with pytest.raises(SystemExit, match="KeyringLocked") as stopped:
        _common.get_token("canvas-token")
    assert "detail" not in str(stopped.value)


def test_no_keyring_at_all_is_explained(monkeypatch, no_env_token):
    """The real package's "fail" backend answers None rather than raising."""
    fake_keyring(monkeypatch, lambda service, username: None, backend="fail")
    with pytest.raises(SystemExit, match="no keyring that Python can read"):
        _common.get_token("canvas-token")


def test_a_missing_keyring_package_is_explained(monkeypatch, no_env_token):
    monkeypatch.setitem(sys.modules, "keyring", None)
    with pytest.raises(SystemExit, match="Install the `keyring` package"):
        _common.get_token("canvas-token")


def test_macos_reads_the_keychain(monkeypatch, no_env_token):
    monkeypatch.setattr(sys, "platform", "darwin")
    run = mock.Mock(return_value=types.SimpleNamespace(returncode=0, stdout="abc\n"))
    monkeypatch.setattr(_common.subprocess, "run", run)
    assert _common.get_token("canvas-token") == "abc"
    assert run.call_args.args[0] == [
        "security", "find-generic-password", "-s", "canvas-token", "-w"]


def test_the_environment_variable_comes_first(monkeypatch, no_env_token):
    monkeypatch.setenv("CANVAS_TOKEN", " abc ")
    monkeypatch.setitem(sys.modules, "keyring", None)
    assert _common.get_token("canvas-token") == "abc"
