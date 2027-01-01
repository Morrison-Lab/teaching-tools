"""Exercise the setup CLI with synthetic course content; never use a real token."""
import json
import os
import stat
import tempfile
from unittest.mock import Mock

import pytest
import yaml

from test_setup_course import FakeCourse, Obj, sc


def configure(tmp_path, monkeypatch, *courses):
    config = tmp_path / "setup.yml"
    config.write_text(yaml.safe_dump({
        "url": "https://example.invalid",
        "courses": [{"id": course.id} for course in courses],
        "settings": {"apply_assignment_group_weights": True},
    }))
    canvas = Mock()
    canvas.get_course.side_effect = lambda course_id, **_: next(
        course for course in courses if course.id == course_id
    )
    monkeypatch.setattr(sc, "connect", Mock(return_value=canvas))
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    return config, canvas


def test_apply_saves_all_old_values_before_writing_and_replans(tmp_path, monkeypatch, capsys):
    first = FakeCourse()
    second = FakeCourse(id=2)
    config, canvas = configure(tmp_path, monkeypatch, first, second)
    # A write observes the complete snapshot before changing either course.
    def update(course, fields):
        backups = list(tmp_path.glob("canvas-setup-before-*.json"))
        assert len(backups) == 1
        if os.name == "posix":
            assert stat.S_IMODE(backups[0].stat().st_mode) & 0o077 == 0
        assert json.loads(backups[0].read_text()) == [
            {"course_id": i, "steps": [{
                "kind": "update", "label": "course settings",
                "target": {"type": "course", "id": i},
                "old": {"apply_assignment_group_weights": False},
            }]}
            for i in (1, 2)
        ]
        course.__dict__.update(fields)

    for target in (first, second):
        target.update = lambda course, target=target: update(target, course)
    # An extra page is harmless during verification.
    first.pages = [Obj(title="Extra", url="extra")]
    sc.main([str(config), "--apply"])
    output = capsys.readouterr().out
    assert "False -> True" in output
    assert "Saved previous values:" in output
    assert output.count("Applied and verified.") == 2
    assert [call.args[0] for call in canvas.get_course.call_args_list] == [1, 2, 1, 2]


def test_apply_reports_remaining_change_instead_of_success(tmp_path, monkeypatch, capsys):
    course = FakeCourse()
    # FakeCourse records the settings write but does not change its stored setting.
    config, canvas = configure(tmp_path, monkeypatch, course)
    with pytest.raises(SystemExit, match="apply did not converge"):
        sc.main([str(config), "--apply"])
    assert course.updates == [{"apply_assignment_group_weights": True}]
    assert canvas.get_course.call_count == 2
    output = capsys.readouterr().out
    assert "Remaining plan:" in output
    assert "Applied and verified." not in output
    assert len(list(tmp_path.glob("canvas-setup-before-*.json"))) == 1


def test_dry_run_reports_old_values_without_saving_or_writing(tmp_path, monkeypatch, capsys):
    course = FakeCourse()
    config, canvas = configure(tmp_path, monkeypatch, course)
    sc.main([str(config)])
    assert "False -> True" in capsys.readouterr().out
    assert course.updates == []
    assert canvas.get_course.call_count == 1
    assert not list(tmp_path.glob("canvas-setup-before-*.json"))


def test_backup_failure_prevents_all_writes(tmp_path, monkeypatch):
    course = FakeCourse()
    config, _ = configure(tmp_path, monkeypatch, course)
    monkeypatch.setattr(tempfile, "NamedTemporaryFile", Mock(side_effect=OSError("disk full")))
    with pytest.raises(OSError, match="disk full"):
        sc.main([str(config), "--apply"])
    assert course.updates == []


def test_partial_backup_failure_prevents_all_writes(tmp_path, monkeypatch):
    course = FakeCourse()
    config, _ = configure(tmp_path, monkeypatch, course)

    def interrupted_dump(data, file, **kwargs):
        file.write("[")
        raise OSError("disk full")

    monkeypatch.setattr(sc.json, "dump", interrupted_dump)
    with pytest.raises(OSError, match="disk full"):
        sc.main([str(config), "--apply"])
    assert course.updates == []
    assert not list(tmp_path.glob("canvas-setup-before-*.json"))


def test_grading_side_effect_is_reported(tmp_path, monkeypatch, capsys):
    assignment = Obj(
        id=3, name="Practice", published=False, grading_type="points",
        points_possible=10, submission_types=["online_upload"],
    )
    course = FakeCourse(assignments=[assignment])
    config, _ = configure(tmp_path, monkeypatch, course)
    settings = yaml.safe_load(config.read_text())
    settings.pop("settings")
    settings["assignments"] = [{
        "name": "Practice", "grading_type": "not_graded",
        "points_possible": 10, "submission_types": ["online_upload"],
    }]
    config.write_text(yaml.safe_dump(settings))

    def canvas_edit(assignment):
        # Changing grading_type causes Canvas to change other stored fields.
        course.assignments[0].grading_type = assignment["grading_type"]
        course.assignments[0].points_possible = 0
        course.assignments[0].submission_types = ["not_graded"]

    assignment.edit = canvas_edit
    with pytest.raises(SystemExit, match="apply did not converge"):
        sc.main([str(config), "--apply"])
    before = json.loads(next(tmp_path.glob("canvas-setup-before-*.json")).read_text())
    step = before[0]["steps"][0]
    assert step["target"] == {"type": "assignment", "id": 3}
    assert step["old"] == {
        "grading_type": "points", "points_possible": 10, "submission_types": ["online_upload"],
    }
    report = capsys.readouterr().out
    assert "points_possible: 0 -> 10" in report
    assert "submission_types: ['not_graded'] -> ['online_upload']" in report


def test_backup_retains_long_old_html_and_existing_group_rules():
    from test_setup_course import FakeGroup

    html = "<p>" + "original text " * 30 + "</p>"
    group = FakeGroup(id=2, name="Exams", group_weight=100, position=1, rules={"drop_lowest": 0})
    course = FakeCourse(pages=[Obj(title="Home", url="home", body=html)], groups=[group])
    group.course = course
    plan = sc.plan_course(course, {
        "pages": [{"title": "Home", "body": "<p>New</p>"}],
        "assignment_groups": [{"name": "Exams", "weight": 100, "rules": {"drop_lowest": 1}}],
    })
    assert plan.backup() == [
        {"kind": "update", "label": "page Home", "target": {"type": "page", "url": "home"},
         "old": {"body": html}},
        {"kind": "late", "label": "group Exams rules",
         "target": {"type": "assignment_group", "id": 2}, "old": {"rules": {"drop_lowest": 0}}},
    ]
