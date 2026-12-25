"""deny_list.py: the rules that keep Claude Code from reading student records."""

import csv
import json
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import deny_list  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]


def rows(kind):
    with deny_list.RECORDS.open(newline="") as f:
        return [r["name"] for r in csv.DictReader(f) if r["kind"] == kind]


def test_every_listed_command_exists():
    """A misspelled or renamed command would leave a rule that refuses nothing."""
    commands = deny_list.read_commands()
    # `user` is an argument of `context set`, not a command.
    assert [c for c in rows("command") if c.removesuffix(" user") not in commands] == []


def test_every_command_about_people_is_listed():
    """Names that announce student data; the rest were read by hand."""
    listed = [c.split() for c in rows("command")]
    people = {"users", "students", "recent-students", "members", "memberships", "enrollments",
              "submissions", "sessions", "grades", "statistics", "results", "extensions", "logins", "conferences"}
    unlisted = [c for c in deny_list.read_commands() if people & set(c.split())
                and not any(c.split()[:len(w)] == w for w in listed)]
    assert unlisted == []


def test_aliases_are_refused_too():
    rules = deny_list.deny_rules()
    for name in ("quizzes submissions", "quiz submissions", "quizzes sub", "quiz sub", "pr", "shell"):
        assert f"Bash(canvas {name}:*)" in rules


@pytest.mark.parametrize("command, refused", [
    ("canvas users list", True),
    ("canvas --quiet users list", True),
    ("canvas quiz -o json sub list", True),
    ("canvas groups categories --quiet users 5", True),
    ("canvas files list --group-id 3", True),
    ("canvas calendar list --context course_1", False),
    ("canvas pages list --course-id 1 --output json", False),
    ("canvas quizzes list --course-id 1", False),
    ("canvas assignments get 5 --course-id 1", False),
    ("canvas files list --course-id 1", False),
])
def test_which_commands_are_refused(command, refused):
    """Matches the way code.claude.com/docs/en/permissions describes: `*` is
    any text, and a trailing `:*` or ` *` also matches nothing."""
    def pattern(rule):
        body = deny_list.same(rule)[len("Bash("):-1]
        end = "( .*)?" if body.endswith(" *") else ""
        body = body.removesuffix(" *")
        return ".*".join(map(re.escape, body.split("*"))) + end
    assert any(re.fullmatch(pattern(r), command) for r in deny_list.deny_rules()) == refused


@pytest.fixture
def run(monkeypatch, tmp_path):
    path = tmp_path / ".claude" / "settings.json"

    def run(settings, *args):
        if settings is not None:
            path.parent.mkdir(exist_ok=True)
            path.write_text(json.dumps(settings))
        monkeypatch.setattr(sys, "argv", ["deny_list.py", str(path), *args])
        deny_list.main()
        return json.loads(path.read_text())
    return run


def test_check_fails_until_the_rules_are_written(run, capsys):
    before = {"model": "x", "permissions": {"allow": ["Bash(ls)"], "deny": ["Bash(rm *)", "Bash(canvas users *)"]}}
    with pytest.raises(SystemExit, match="lacks these"):
        run(before)
    assert "canvas users" not in capsys.readouterr().out  # `users *` is the same rule as `users:*`
    after = run(before, "--write")
    assert after["model"] == "x" and after["permissions"]["allow"] == ["Bash(ls)"]
    assert after["permissions"]["deny"][:2] == before["permissions"]["deny"]
    assert run(None) == after  # the check passes and changes nothing


def test_a_missing_settings_file_fails_the_check(run):
    with pytest.raises(SystemExit, match="does not exist"):
        run(None)


def test_this_repository_refuses_them():
    settings = json.loads((ROOT / ".claude" / "settings.json").read_text())
    assert deny_list.missing(settings) == []
