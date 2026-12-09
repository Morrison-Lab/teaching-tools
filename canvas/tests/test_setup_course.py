"""Self-test for setup_course.py against a fake course; no network.

Run: python3 canvas/tests/test_setup_course.py
"""

import datetime as dt
import sys
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import setup_course as sc  # noqa: E402

PT = dt.timezone(dt.timedelta(hours=-8))
PDT = dt.timezone(dt.timedelta(hours=-7))


class Obj(SimpleNamespace):
    """A Canvas object that records its edits."""

    def edit(self, **kwargs):
        self.__dict__.setdefault("edits", []).append(kwargs)
        for value in kwargs.values():
            if isinstance(value, dict):
                for k, v in value.items():
                    setattr(self, k, v)


class FakeModule(Obj):
    def get_module_items(self, **kwargs):
        assert not kwargs, kwargs   # never ask for student data
        return self.items

    def create_module_item(self, module_item):
        item = Obj(published=True, **{k: v for k, v in module_item.items()
                                       if k in ("title", "indent", "external_url", "new_tab")})
        self.items.append(item)
        self.created.append(module_item)
        return item


class FakeCourse(Obj):
    def __init__(self, **kwargs):
        defaults = dict(id=1, name="Test", default_view="modules",
                        apply_assignment_group_weights=False, syllabus_body="",
                        pages=[], groups=[], assignments=[], modules=[], updates=[])
        super().__init__(**{**defaults, **kwargs})

    def update(self, course):
        self.updates.append(course)

    def get_pages(self):
        return self.pages

    def create_page(self, wiki_page):
        page = Obj(url=wiki_page["title"].lower().replace(" ", "-"), **wiki_page)
        self.pages.append(page)
        return page

    def get_assignment_groups(self, **kwargs):
        assert not kwargs, kwargs
        return self.groups

    def create_assignment_group(self, name, **kwargs):
        group = Obj(id=100 + len(self.groups), name=name, **kwargs)
        self.groups.append(group)
        return group

    def get_assignments(self, **kwargs):
        assert not kwargs, kwargs
        return self.assignments

    def create_assignment(self, assignment):
        made = Obj(id=200 + len(self.assignments), **assignment)
        self.assignments.append(made)
        return made

    def get_modules(self, **kwargs):
        assert not kwargs, kwargs
        return self.modules

    def create_module(self, module):
        made = FakeModule(id=300 + len(self.modules), items=[], created=[], published=False, **module)
        self.modules.append(made)
        return made


CONFIG = {
    "url": "https://example.instructure.com",
    "timezone": "America/Los_Angeles",
    "courses": [
        {"id": 1, "vars": {"section": "A", "final": "2027-03-16T10:30"}},
        {"id": 2, "vars": {"section": "B", "final": "2027-03-18T10:30"}},
    ],
    "settings": {"apply_assignment_group_weights": True},
    "front_page": {"title": "Home", "body": "<p>Section {{section}}</p>"},
    "assignment_groups": [
        {"name": "Labs", "weight": 40},
        {"name": "Exams", "weight": 60, "rules": {"drop_lowest": 1}},
    ],
    "assignments": [
        {"name": "Lab 1", "group": "Labs", "points_possible": 100, "due_at": "2027-01-11T22:00"},
        {"name": "Final", "group": "Exams", "due_at": "{{final}}"},
    ],
    "modules": [
        {"name": "Week 1", "items": [
            {"type": "SubHeader", "title": "Readings"},
            {"type": "ExternalUrl", "title": "Sets", "url": "https://x/sets", "indent": 1},
            {"type": "Assignment", "title": "Lab 1"},
            {"type": "Page", "title": "Home"},
        ]},
    ],
}


def run(course, config):
    plan = sc.plan_course(course, config)
    with redirect_stdout(StringIO()):
        plan.report()
    plan.apply()
    return plan


class SetupTest(unittest.TestCase):
    def configs(self):
        return dict(sc.course_configs(CONFIG))

    def test_vars_and_times_per_course(self):
        configs = self.configs()
        self.assertEqual(configs[1]["front_page"]["body"], "<p>Section A</p>")
        self.assertEqual(configs[2]["assignments"][1]["due_at"],
                         dt.datetime(2027, 3, 18, 10, 30, tzinfo=PDT))  # after the DST change
        lab = configs[1]["assignments"][0]["due_at"]
        self.assertEqual(lab.utcoffset(), dt.timedelta(hours=-8))

    def test_unknown_var_refused(self):
        with self.assertRaises(ValueError):
            sc.substitute("{{nope}}", {})

    def test_item_naming_missing_assignment_refused(self):
        bad = {**CONFIG, "modules": [{"name": "W", "items": [
            {"type": "Assignment", "title": "Lab 9"}]}]}
        with self.assertRaises(ValueError):
            list(sc.course_configs(bad))

    def test_builds_empty_course_then_is_idempotent(self):
        course = FakeCourse()
        config = self.configs()[1]
        run(course, config)
        self.assertEqual(course.updates, [{"apply_assignment_group_weights": True}])
        self.assertEqual([g.name for g in course.groups], ["Labs", "Exams"])
        self.assertEqual(course.groups[1].rules, {"drop_lowest": 1})
        self.assertTrue(all(a.published is False for a in course.assignments))
        self.assertEqual(course.assignments[0].due_at, "2027-01-11T22:00:00-08:00")
        module = course.modules[0]
        self.assertEqual([c["type"] for c in module.created],
                         ["SubHeader", "ExternalUrl", "Assignment", "Page"])
        self.assertEqual(module.created[2]["content_id"], course.assignments[0].id)
        self.assertEqual(module.created[3]["page_url"], "home")
        # Canvas published the new subheader and link; the script unpublished them.
        self.assertFalse(module.items[0].published)
        self.assertFalse(module.items[1].published)
        home = course.pages[0]
        self.assertTrue(home.front_page and home.published)

        # Second run, with Canvas now holding what the first made.
        course.apply_assignment_group_weights = True
        for g in course.groups:
            g.group_weight = {"Labs": 40, "Exams": 60}[g.name]
            g.position = [x.name for x in course.groups].index(g.name) + 1
        module.name, module.position = "Week 1", 1
        plan = sc.plan_course(course, config)
        kinds = {k for k, *_ in plan.steps}
        self.assertEqual(kinds - {"extra"}, set(), plan.steps)

    def test_never_unpublishes(self):
        course = FakeCourse(assignments=[Obj(id=5, name="Lab 1", published=True,
                                             assignment_group_id=None, points_possible=100,
                                             due_at="2027-01-12T06:00:00Z")])
        plan = sc.plan_course(course, self.configs()[1])
        lab = [s for s in plan.steps if s[1] == "assignment Lab 1"]
        self.assertEqual(lab[0][0], "update")
        self.assertNotIn("published", lab[0][2])
        self.assertEqual(set(lab[0][2]), {"group"})

    def test_create_false_never_creates(self):
        config = self.configs()[1]
        config["assignments"].append({"name": "Quiz", "group": "Labs", "create": False})
        config["modules"][0]["items"].append({"type": "Assignment", "title": "Quiz"})
        course = FakeCourse()
        plan = run(course, config)
        self.assertNotIn("Quiz", [a.name for a in course.assignments])
        labels = [(k, label) for k, label, *_ in plan.steps]
        self.assertIn(("missing", "assignment Quiz (made elsewhere; not created here)"), labels)
        self.assertIn(("skip", "item Week 1 / Quiz (no such assignment in Canvas yet)"), labels)

    def test_external_url_in_other_module_not_doubled(self):
        other = FakeModule(id=9, name="Start Here", position=1, created=[], items=[
            Obj(title="Sets link", external_url="https://x/sets")])
        course = FakeCourse(modules=[other])
        plan = sc.plan_course(course, self.configs()[1])
        self.assertIn(("skip", "item Week 1 / Sets (already linked in Start Here)"),
                      [(k, label) for k, label, *_ in plan.steps])
        self.assertIn(("extra", "module Start Here"), [(k, label) for k, label, *_ in plan.steps])


if __name__ == "__main__":
    unittest.main()
