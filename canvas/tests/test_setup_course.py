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


class FakeAssignment(Obj):
    """An assignment that records the section overrides made on it."""

    def create_override(self, assignment_override):
        self.__dict__.setdefault("overrides_made", []).append(assignment_override)
        return Obj(**assignment_override)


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


class FakeGroup(Obj):
    """An assignment group that refuses drop rules as Canvas does."""

    def edit(self, **kwargs):
        check_drop_rules(self.course, self.id, kwargs.get("rules"))
        super().edit(**kwargs)
        if "rules" in kwargs:
            self.rules = kwargs["rules"]


def check_drop_rules(course, group_id, rules):
    """Canvas: "Drop rules cannot be higher than the number of assignments".

    group_id None means a group being created, which holds no assignments.
    """
    count = 0 if group_id is None else sum(
        1 for a in course.assignments if a.__dict__.get("assignment_group_id") == group_id)
    for key in ("drop_lowest", "drop_highest"):
        if (rules or {}).get(key, 0) > count:
            raise ValueError("Drop rules cannot be higher than the number of assignments")


class FakeCourse(Obj):
    def __init__(self, **kwargs):
        defaults = dict(id=1, name="Test", default_view="modules",
                        apply_assignment_group_weights=False, syllabus_body="",
                        pages=[], groups=[], assignments=[], modules=[], updates=[])
        super().__init__(**{**defaults, **kwargs})
        if "_requester" not in kwargs:
            self._requester = FakeRequester(course_id=self.id)

    def update(self, course):
        # Canvas: "A Front Page is required" for the wiki home view.
        if course.get("default_view") == "wiki" and \
                not any(getattr(p, "front_page", False) for p in self.pages):
            raise ValueError("A Front Page is required")
        self.updates.append(course)

    def get_assignment_group(self, group_id):
        return next(g for g in self.groups if g.id == group_id)

    def get_pages(self):
        # Canvas lists pages without their bodies.
        return [Obj(**{k: v for k, v in p.__dict__.items() if k != "body"}) for p in self.pages]

    def get_page(self, url):
        return next(p for p in self.pages if p.url == url)

    def create_page(self, wiki_page):
        page = Obj(url=wiki_page["title"].lower().replace(" ", "-"), **wiki_page)
        self.pages.append(page)
        return page

    def get_assignment_groups(self, **kwargs):
        assert not kwargs, kwargs
        return self.groups

    def create_assignment_group(self, name, **kwargs):
        check_drop_rules(self, None, kwargs.get("rules"))   # a new group is empty
        group = FakeGroup(id=100 + len(self.groups), name=name, course=self, **kwargs)
        self.groups.append(group)
        return group

    def get_assignments(self, **kwargs):
        # Stored dates only: by default Canvas lays the caller's section
        # overrides over them, and the script would then rewrite them each run.
        assert kwargs == {"override_assignment_dates": False}, kwargs
        return self.assignments

    def create_assignment(self, assignment):
        made = FakeAssignment(id=200 + len(self.assignments), **assignment)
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

    def test_front_page_before_wiki_view(self):
        config = self.configs()[1]
        config["settings"] = {**config["settings"], "default_view": "wiki"}
        course = FakeCourse()
        run(course, config)   # the fake refuses wiki before a front page exists
        self.assertEqual(course.updates[0]["default_view"], "wiki")

    def test_new_group_created_without_rules_then_given_them_last(self):
        course = FakeCourse()
        plan = run(course, self.configs()[1])
        steps = [(k, label, fields) for k, label, fields, _ in plan.steps]
        self.assertIn(("create", "group Exams", {"group_weight": 60, "position": 2}), steps)
        self.assertEqual(steps[-1], ("late", "group Exams rules", {"rules": {"drop_lowest": 1}}))

    def test_rules_on_existing_empty_group_wait_for_assignments(self):
        exams = FakeGroup(id=7, name="Exams", group_weight=60, position=2, rules={})
        course = FakeCourse(groups=[exams])
        exams.course = course
        plan = run(course, self.configs()[1])   # the fake refuses rules on an empty group
        self.assertEqual(exams.rules, {"drop_lowest": 1})
        late = [(label, fields) for k, label, fields, _ in plan.steps if k == "late"]
        self.assertEqual(late, [("group Exams rules", {"rules": {"drop_lowest": 1}})])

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

    def test_new_items_follow_live_positions_when_they_have_gaps(self):
        module = FakeModule(id=9, name="Week 1", position=1, created=[], items=[
            Obj(title="Introduction", position=1, indent=0),
            Obj(title="In class", position=10, indent=0),
            Obj(title="Homework", position=11, indent=0),
        ])
        course = FakeCourse(modules=[module])
        config = {"modules": [{"name": "Week 1", "items": [
            {"type": "SubHeader", "title": "Introduction"},
            {"type": "SubHeader", "title": "In class"},
            {"type": "SubHeader", "title": "Exercise"},
            {"type": "SubHeader", "title": "Discussion"},
            {"type": "SubHeader", "title": "Homework"},
            {"type": "SubHeader", "title": "Review"},
        ]}]}
        plan = sc.plan_course(course, config)
        creates = [(label, fields["position"])
                   for kind, label, fields, _ in plan.steps if kind == "create"]
        self.assertEqual(creates, [
            ("item Week 1 / Exercise", 11),
            ("item Week 1 / Discussion", 12),
            ("item Week 1 / Review", 14),
        ])
        plan.apply()
        self.assertEqual([item["position"] for item in module.created], [11, 12, 14])
        self.assertEqual(module.items[1].position, 10)

    def test_skipped_items_do_not_consume_positions(self):
        course = FakeCourse()
        config = {"modules": [{"name": "Week 1", "items": [
            {"type": "SubHeader", "title": "Introduction"},
            {"type": "Assignment", "title": "Not created"},
            {"type": "SubHeader", "title": "In class"},
        ]}]}
        plan = run(course, config)
        self.assertEqual([item["position"] for item in course.modules[0].created], [1, 2])
        self.assertIn(("skip", "item Week 1 / Not created (no such assignment in Canvas yet)"),
                      [(kind, label) for kind, label, *_ in plan.steps])

    def test_external_url_in_other_module_not_doubled(self):
        other = FakeModule(id=9, name="Start Here", position=1, created=[], items=[
            Obj(title="Sets link", external_url="https://x/sets")])
        course = FakeCourse(modules=[other])
        plan = sc.plan_course(course, self.configs()[1])
        self.assertIn(("skip", "item Week 1 / Sets (already linked in Start Here)"),
                      [(k, label) for k, label, *_ in plan.steps])
        self.assertIn(("extra", "module Start Here"), [(k, label) for k, label, *_ in plan.steps])


SECTIONS_CONFIG = {
    "url": "https://example.instructure.com",
    "timezone": "America/Los_Angeles",
    "courses": [
        {"id": 1, "vars": {"class_end": "11:50"},
         "sections": [
             {"id": 71, "name": "A", "vars": {"class_end": "11:50"}},
             {"id": 72, "name": "B", "vars": {"class_end": "09:50"}},
         ]},
    ],
    "assignment_groups": [{"name": "Exams", "weight": 100}],
    "assignments": [
        {"name": "Midterm", "group": "Exams", "due_at": "2027-01-29T{{class_end}}"},
        {"name": "Lab 1", "group": "Exams", "due_at": "2027-01-11T22:00"},
    ],
}


class FakeResponse:
    def __init__(self, data):
        self.data = data

    def json(self):
        return self.data


class FakeRequester:
    """Canvas's HTTP layer: answers the section and override paths, records the rest."""

    def __init__(self, course_id=1, overrides=None, missing_sections=()):
        self.course_id = course_id
        self.overrides = overrides or {}   # (section id, assignment id) -> override JSON
        self.missing_sections = set(missing_sections)
        self.calls = []

    def request(self, method, endpoint, _kwargs=None, **kwargs):
        from canvasapi.exceptions import ResourceDoesNotExist

        self.calls.append((method, endpoint, _kwargs))
        parts = endpoint.split("/")
        is_override_get = method == "GET" and parts[0] == "sections" and len(parts) == 5
        if is_override_get:
            found = self.overrides.get((int(parts[1]), int(parts[3])))
            if found is None:
                raise ResourceDoesNotExist("Not Found")
            return FakeResponse(dict(found))
        is_section_get = method == "GET" and parts[0] == "sections"
        missing = is_section_get and int(parts[1]) in self.missing_sections
        if missing:
            raise ResourceDoesNotExist("Not Found")
        if is_section_get:
            return FakeResponse({"id": int(parts[1]), "course_id": self.course_id})
        return FakeResponse({})


class SectionOverrideTest(unittest.TestCase):
    def setUp(self):
        self.saved = sc.read_section_override
        self.existing = {}   # (section id, assignment id) -> override
        sc.read_section_override = lambda course, section_id, assignment: \
            self.existing.get((section_id, assignment.id))

    def tearDown(self):
        sc.read_section_override = self.saved

    def config(self):
        return dict(sc.course_configs(SECTIONS_CONFIG))[1]

    def test_section_in_another_course_refused(self):
        course = FakeCourse(_requester=FakeRequester(course_id=999))
        with self.assertRaises(ValueError):
            sc.plan_course(course, self.config())

    def test_section_not_found_refused(self):
        course = FakeCourse(_requester=FakeRequester(missing_sections=[72]))
        with self.assertRaises(ValueError):
            sc.plan_course(course, self.config())

    def test_canvas_call_creating_override_on_new_assignment(self):
        """The real Assignment.create_override, on a fake HTTP layer."""
        from canvasapi.assignment import Assignment

        requester = FakeRequester()
        course = FakeCourse(_requester=requester)

        def create_assignment(assignment):
            made = Assignment(requester, {"id": 200 + len(course.assignments), "course_id": 1,
                                          **assignment})
            course.assignments.append(made)
            return made
        course.create_assignment = create_assignment
        run(course, self.config())
        posts = [(endpoint, body) for method, endpoint, body in requester.calls if method == "POST"]
        self.assertEqual(posts, [
            ("courses/1/assignments/200/overrides",
             [("assignment_override[course_section_id]", 71),
              ("assignment_override[due_at]", "2027-01-29T11:50:00-08:00")]),
            ("courses/1/assignments/200/overrides",
             [("assignment_override[course_section_id]", 72),
              ("assignment_override[due_at]", "2027-01-29T09:50:00-08:00")]),
        ])

    def test_override_no_longer_wanted_reported_as_extra(self):
        lab = FakeAssignment(id=6, name="Lab 1", published=False, assignment_group_id=None,
                             due_at="2027-01-12T06:00:00Z")
        course = FakeCourse(assignments=[lab], _requester=FakeRequester())
        self.existing = {(71, 6): Obj(id=3, course_section_id=71, due_at="2027-01-12T06:00:00Z")}
        plan = sc.plan_course(course, self.config())
        labels = [(k, label) for k, label, *_ in plan.steps]
        self.assertIn(("extra", "override Lab 1 / section A"), labels)

    def test_canvas_calls_for_a_section_override(self):
        """The real read_section_override and AssignmentOverride.edit, on a fake HTTP layer."""
        sc.read_section_override = self.saved
        requester = FakeRequester(overrides={(72, 5): {
            "id": 9, "assignment_id": 5, "course_section_id": 72,
            "due_at": "2027-01-29T19:50:00Z", "unlock_at": None, "lock_at": None}})
        group = FakeGroup(id=100, name="Exams", group_weight=100, position=1, rules={})
        midterm = FakeAssignment(id=5, name="Midterm", published=False, assignment_group_id=100,
                                 due_at="2027-01-29T19:50:00Z")
        course = FakeCourse(groups=[group], assignments=[midterm], _requester=requester)
        group.course = course
        run(course, self.config())
        gets = [endpoint for method, endpoint, _ in requester.calls if method == "GET"]
        self.assertIn("sections/71", gets)
        self.assertIn("sections/72/assignments/5/override", gets)
        puts = [(endpoint, body) for method, endpoint, body in requester.calls if method == "PUT"]
        self.assertEqual(puts, [("courses/1/assignments/5/overrides/9", [
            ("assignment_override[due_at]", "2027-01-29T09:50:00-08:00"),
            ("assignment_override[lock_at]", None),
            ("assignment_override[unlock_at]", None)])])
        # Section A had no override (404), so one was created on the assignment.
        self.assertEqual(midterm.overrides_made,
                         [{"course_section_id": 71, "due_at": "2027-01-29T11:50:00-08:00"}])

    def test_section_dates_only_where_a_section_differs(self):
        midterm, lab = self.config()["assignments"]
        self.assertEqual(midterm["due_at"], dt.datetime(2027, 1, 29, 11, 50, tzinfo=PT))
        self.assertEqual(
            [(s["section_id"], s["due_at"]) for s in midterm["section_dates"]],
            [(71, dt.datetime(2027, 1, 29, 11, 50, tzinfo=PT)),
             (72, dt.datetime(2027, 1, 29, 9, 50, tzinfo=PT))])
        self.assertNotIn("section_dates", lab)

    def test_new_assignment_gets_an_override_per_section(self):
        course = FakeCourse()
        plan = run(course, self.config())
        midterm = next(a for a in course.assignments if a.name == "Midterm")
        self.assertNotIn("section_dates", midterm.__dict__)
        self.assertEqual(midterm.overrides_made, [
            {"course_section_id": 71, "due_at": "2027-01-29T11:50:00-08:00"},
            {"course_section_id": 72, "due_at": "2027-01-29T09:50:00-08:00"},
        ])
        labels = [(k, label) for k, label, *_ in plan.steps]
        self.assertIn(("create", "override Midterm / section B"), labels)

    def test_existing_override_updated_keeping_unmanaged_times(self):
        group = FakeGroup(id=100, name="Exams", group_weight=100, position=1, rules={})
        midterm = FakeAssignment(id=5, name="Midterm", published=False, assignment_group_id=100,
                                 due_at="2027-01-29T19:50:00Z")
        course = FakeCourse(groups=[group], assignments=[midterm])
        group.course = course
        right = Obj(id=8, course_section_id=71, due_at="2027-01-29T19:50:00Z",
                    unlock_at=None, lock_at=None)
        wrong = Obj(id=9, course_section_id=72, due_at="2027-01-29T19:50:00Z",
                    unlock_at="2027-01-20T08:00:00Z", lock_at=None)
        self.existing = {(71, 5): right, (72, 5): wrong}
        plan = run(course, self.config())
        steps = {label: (k, fields) for k, label, fields, _ in plan.steps}
        self.assertNotIn("override Midterm / section A", steps)
        self.assertEqual(steps["override Midterm / section B"][0], "update")
        # Canvas clears an override's time it is not sent, so the unlock time is sent back.
        self.assertEqual(wrong.edits, [{"assignment_override": {
            "due_at": "2027-01-29T09:50:00-08:00",
            "unlock_at": "2027-01-20T08:00:00Z", "lock_at": None}}])
        self.assertFalse(hasattr(right, "edits"))


if __name__ == "__main__":
    unittest.main()
