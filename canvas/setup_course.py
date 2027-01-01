# /// script
# requires-python = ">=3.9"
# dependencies = [
#     "canvasapi",
#     "keyring; sys_platform != 'darwin'",
#     "pyyaml",
# ]
# ///
"""
Set up the structure of one or more Canvas courses from a YAML file: course
settings, the home page and other pages, assignment groups and their weights,
placeholder assignments, and modules with their items.
Course-agnostic: the course's own repository holds the file.

Run it again and nothing changes unless the file changed. Everything is
matched by name (a module item by its title within its module), created if
missing, and updated only in the fields the file sets that differ.
Nothing is ever deleted: a group, assignment, page, module or item that
Canvas has and the file does not is listed as "extra" and left alone.

Published state: a module, item, assignment or page is created unpublished
unless the file says `published: true`, and the script never unpublishes
anything that is published in Canvas. Publishing a module through the API
publishes every item in it, so the script never publishes a module.
The home page has to be published to be the front page, so it is.

Order: pages come before course settings (default_view: wiki needs the front
page to exist), and a group's rules are set last, as a "late" step, because
Canvas refuses a drop rule on a group with fewer assignments than it drops.

Without --apply it is a dry run that prints what it would do and writes nothing.

Usage:
    uv run setup_course.py path/to/canvas-setup.yml            # dry run, every course
    uv run setup_course.py path/to/canvas-setup.yml --apply    # writes to Canvas
    uv run setup_course.py path/to/canvas-setup.yml --course 1931969
    uv run setup_course.py path/to/canvas-setup.yml --check    # no Canvas call: does the file resolve?

File:

    url: https://wwu.instructure.com
    timezone: America/Los_Angeles      # for times written without an offset
    dates_from: https://example.org/dates.yml   # optional: keyed dates (course_dates.py),
                                       # used anywhere as "{{date.midterm-1}}T11:50"
    courses:                           # one entry per Canvas course
      - id: 1931969
        vars: {section: "13746", final_date: 2027-03-16}
        sections:                      # optional: sections in one course whose
          - id: 2194648                # times differ, by Canvas section ID
            name: "13746"              # shown in the report only
            vars: {class_end: "11:50"}
          - id: 2194647
            name: "13748"
            vars: {class_end: "09:50"}
    # In every string below, {{name}} is replaced by that course's vars[name],
    # so one file can set up several sections that differ only in a few values.
    # When a course lists sections, an assignment's due_at, unlock_at and
    # lock_at are filled in again with each section's vars laid over the
    # course's. If any section's times differ from the assignment's own, every
    # section gets an assignment override with its times; the assignment keeps
    # the times from the course's vars. An override is matched by section; one
    # the file no longer asks for is reported as extra and left alone.
    settings:                          # PUT /courses/:id, compared field by field
      default_view: wiki               # wiki = the front page
      apply_assignment_group_weights: true
      syllabus_body: "<p>...</p>"
    front_page:
      title: Home
      body: "<p>...</p>"
    pages:
      - title: How to get help
        body: "<p>...</p>"
    assignment_groups:                 # matched by name
      - name: Homework
        weight: 10
        rules: {drop_lowest: 1}        # optional
    assignments:                       # matched by name; only the fields given are synced
      - name: Lab 1
        group: Programming labs        # an assignment_groups name
        points_possible: 100
        due_at: "2027-01-11T22:00"     # local time in `timezone`, or with an offset
        submission_types: [online_upload]
      - name: Homework 1               # owned by sync_assignments.py: give only
        group: Homework                # what this file should set
      - name: Syllabus quiz            # made another way (a QTI import):
        group: Syllabus quiz           # never created here, only regrouped
        create: false
    modules:                           # matched by name, kept in this order
      - name: "Week 1"
        items:                         # matched by title within the module
          - {type: SubHeader, title: Readings}
          - {type: ExternalUrl, title: Sets, url: "https://...", indent: 1}
          - {type: Assignment, title: Lab 1}   # an assignment's name
          - {type: Page, title: How to get help}

An ExternalUrl item whose URL another module already links is reported and
not added again, so an item placed by hand or by another script is not doubled.
Items open in a new tab (`new_tab: true`) unless the file says otherwise.
An item's position is set only when it is created, so reordering the items of
an existing module in the file does not move them in Canvas.

Token: the item named by --keychain-service (default `canvas-token`) in the
macOS keychain, or in the system keyring elsewhere; the CANVAS_TOKEN
environment variable, if set, comes first. The token is never printed.

Student records: this script calls only the course, page, assignment-group,
assignment and module endpoints, and for section times the per-section
override endpoint (GET /sections/:id/assignments/:id/override), which returns
that section's override only, never an ad hoc override that names students,
and GET /sections/:id, without include[], to check that each listed section
is in the course. It never lists an assignment's overrides or a course's
sections: the file names the sections by ID. It passes no student_id or user_id parameter and
no include[] value but `syllabus_body` (course content) on the course itself,
so it reads no roster, submission or grade. The client from _common.py
refuses any other request, and any write without --apply. Keep it that way: those are FERPA education records, and must not be pulled at all.
"""

import argparse
import datetime as dt
import json
import re
import sys
import tempfile
from copy import deepcopy
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import connect  # noqa: E402
from course_dates import fill_dates, load_dates  # noqa: E402

VAR = re.compile(r"\{\{\s*([A-Za-z0-9_]+)\s*\}\}")
TIME_FIELDS = ("due_at", "lock_at", "unlock_at")
ITEM_TYPES = ("SubHeader", "ExternalUrl", "Assignment", "Page")


# ---------------------------------------------------------------- config


def substitute(value, variables):
    """Replace {{name}} in every string of a nested structure."""
    if isinstance(value, str):
        def one(match):
            name = match.group(1)
            if name not in variables:
                raise ValueError(f"no course variable named {name!r}")
            return str(variables[name])
        return VAR.sub(one, value)
    if isinstance(value, list):
        return [substitute(v, variables) for v in value]
    if isinstance(value, dict):
        return {k: substitute(v, variables) for k, v in value.items()}
    return value


def as_time(value, tz):
    """A timezone-aware datetime from a YAML datetime or an ISO string."""
    if isinstance(value, dt.datetime):
        moment = value
    elif isinstance(value, dt.date):
        sys.exit(f"Expected a date and time, got a date: {value}")
    else:
        moment = dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=tz)
    return moment


def course_configs(config, dates=None):
    """Yield (course id, that course's config with its vars filled in).

    `dates` are the keyed calendar dates (course_dates.load_dates); a
    {{date.KEY}} in the file or in a course's vars is filled in first.
    """
    dates = dates or {}
    tz = ZoneInfo(config.get("timezone", "America/Los_Angeles"))
    skip = ("courses", "url", "timezone", "dates_from")
    body = fill_dates({k: v for k, v in config.items() if k not in skip}, dates)
    for course in config["courses"]:
        course_vars = fill_dates(course.get("vars", {}), dates)
        filled = substitute(body, course_vars)
        sections = course.get("sections", [])
        pairs = zip(body.get("assignments", []), filled.get("assignments", []))
        for raw, item in pairs:
            for field in TIME_FIELDS:
                has_time = item.get(field) is not None
                if has_time:
                    item[field] = as_time(item[field], tz)
            section_dates = section_times(raw, item, sections, course_vars, dates, tz)
            if section_dates:
                item["section_dates"] = section_dates
        filled["sections"] = [{"id": s["id"], "name": str(s.get("name", s["id"]))}
                              for s in sections]
        check(filled)
        yield course["id"], filled


def section_times(raw, item, sections, course_vars, dates, tz):
    """Each section's own times for one assignment, or [] when none differ.

    `raw` is the assignment before its {{name}}s were filled in. Each section's
    vars are laid over the course's, and the time fields are filled in again
    with them. When any section's times differ from the assignment's own, every
    section gets an override, so each section's dates are set explicitly and
    none rests on the "Everyone else" dates.
    """
    out = []
    differ = False
    for section in sections:
        section_vars = fill_dates(section.get("vars", {}), dates)
        variables = {**course_vars, **section_vars}
        times = {}
        for field in TIME_FIELDS:
            if raw.get(field) is None:
                continue
            filled = substitute(raw[field], variables)
            times[field] = as_time(filled, tz)
            differ = differ or times[field] != item.get(field)
        label = str(section.get("name", section["id"]))
        out.append({"section_id": section["id"], "section": label, **times})
    return out if differ else []


def check(config):
    """Stop on a file that names something it does not define."""
    groups = {g["name"] for g in config.get("assignment_groups", [])}
    names = [a["name"] for a in config.get("assignments", [])]
    if len(names) != len(set(names)):
        raise ValueError("an assignment name appears twice")
    for item in config.get("assignments", []):
        if "group" in item and item["group"] not in groups:
            raise ValueError(f"{item['name']}: no assignment group {item['group']!r} in the file")
    pages = {p["title"] for p in config.get("pages", [])}
    if config.get("front_page"):
        pages.add(config["front_page"]["title"])
    seen = set()
    for module in config.get("modules", []):
        if module["name"] in seen:
            raise ValueError(f"module {module['name']!r} appears twice")
        seen.add(module["name"])
        titles = [i["title"] for i in module.get("items", [])]
        if len(titles) != len(set(titles)):
            raise ValueError(f"module {module['name']!r} has two items with one title")
        for item in module.get("items", []):
            kind = item.get("type")
            if kind not in ITEM_TYPES:
                raise ValueError(f"{module['name']}: item type {kind!r} is not one of {ITEM_TYPES}")
            if kind == "ExternalUrl" and not item.get("url"):
                raise ValueError(f"{module['name']}: {item['title']!r} has no url")
            if kind == "Assignment" and item["title"] not in names:
                raise ValueError(f"{module['name']}: no assignment {item['title']!r} in the file")
            if kind == "Page" and item["title"] not in pages:
                raise ValueError(f"{module['name']}: no page {item['title']!r} in the file")


# ---------------------------------------------------------------- comparing


def words(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html or "")).strip()


def same(field, want, have):
    if field in ("body", "syllabus_body", "description"):
        return words(want) == words(have)
    if field in TIME_FIELDS:
        if have is None:
            return want is None
        return as_time(have, dt.timezone.utc) == want
    if isinstance(want, float) or isinstance(have, float):
        return have is not None and float(want) == float(have)
    if isinstance(want, list):
        return list(want) == list(have or [])
    return want == have


def diff(want, existing, fields):
    """The fields of `want` (restricted to `fields`) that differ in `existing`."""
    out = {}
    for field in fields:
        if field not in want:
            continue
        if existing is None or not same(field, want[field], getattr(existing, field, None)):
            out[field] = want[field]
    return out


def show(value):
    if isinstance(value, dt.datetime):
        return value.isoformat()
    text = str(value)
    return text if len(text) <= 70 else text[:67] + "..."


# ---------------------------------------------------------------- planning


class Plan:
    def __init__(self):
        self.steps = []   # (kind, label, fields, action)
        self.previous = {}  # step index -> previous values for an existing object
        self.targets = {}   # step index -> Canvas object identifiers

    def add(self, kind, label, fields=None, action=None, *, previous=None, target=None):
        if previous is not None:
            self.previous[len(self.steps)] = deepcopy(previous)
        if target is not None:
            self.targets[len(self.steps)] = target
        self.steps.append((kind, label, fields or {}, action))

    def remember(self, fields, existing, *, previous=None, target=None):
        before = {field: getattr(existing, field, None) for field in fields}
        before.update(previous or {})
        index = len(self.steps)
        self.previous[index] = deepcopy(before)
        if target is not None:
            self.targets[index] = target

    def update(self, label, fields, existing, action, *, previous=None, target=None):
        self.remember(fields, existing, previous=previous, target=target)
        self.add("update", label, fields, action)

    def backup(self):
        """Record planned writes, distinguishing new objects from existing ones."""
        return [
            {"kind": kind, "label": label, "target": self.targets.get(index),
             "old": self.previous.get(index)}
            for index, (kind, label, _, action) in enumerate(self.steps)
            if action is not None
        ]

    def report(self):
        counts = {}
        for index, (kind, label, fields, _) in enumerate(self.steps):
            counts[kind] = counts.get(kind, 0) + 1
            print(f"  {kind:7} {label}")
            for field, value in fields.items():
                before = self.previous.get(index, {})
                if field in before:
                    print(f"          {field}: {show(before[field])} -> {show(value)}")
                else:
                    print(f"          {field}: {show(value)}")
        print("  " + ", ".join(f"{n} {k}" for k, n in sorted(counts.items())))

    def apply(self):
        for _, _, _, action in self.steps:
            if action is not None:
                action()


SETTINGS_FIELDS = ("default_view", "apply_assignment_group_weights", "syllabus_body",
                   "hide_final_grades", "grading_standard_id")
ASSIGNMENT_FIELDS = ("points_possible", "due_at", "lock_at", "unlock_at", "submission_types",
                     "allowed_extensions", "grading_type", "description", "omit_from_final_grade")


def plan_settings(plan, course, settings):
    if not settings:
        return
    changed = diff(settings, course, SETTINGS_FIELDS)
    unknown = set(settings) - set(SETTINGS_FIELDS)
    if unknown:
        raise ValueError(f"settings this script does not know: {sorted(unknown)}")
    if changed:
        plan.update("course settings", changed, course,
                    lambda: course.update(course=dict(changed)),
                    target={"type": "course", "id": course.id})


def plan_pages(plan, course, config, state):
    pages = {p.title: p for p in course.get_pages()}
    wanted = list(config.get("pages", []))
    front = config.get("front_page")
    if front:
        wanted.append({**front, "published": True, "front_page": True})
    for page in wanted:
        title = page["title"]
        old = pages.get(title)
        if old is not None:
            # The page list omits bodies; fetch this one so an unchanged body compares equal.
            old = course.get_page(old.url)
        fields = {"title": title, "body": page.get("body", "")}
        if page.get("front_page"):
            fields["front_page"] = True
            fields["published"] = True
        if old is None:
            create = {**fields, "published": bool(page.get("published", fields.get("published", False)))}
            plan.add("create", f"page {title}", {k: v for k, v in create.items() if k != "body"},
                     lambda c=create: state.setdefault("pages", {}).__setitem__(
                         c["title"], course.create_page(wiki_page=c)))
            continue
        state.setdefault("pages", {})[title] = old
        changed = {}
        if not same("body", fields["body"], getattr(old, "body", None)):
            changed["body"] = fields["body"]
        if fields.get("front_page") and not getattr(old, "front_page", False):
            changed["front_page"] = True
        if fields.get("published") and not getattr(old, "published", False):
            changed["published"] = True
        if changed:
            plan.update(f"page {title}", changed, old,
                        lambda o=old, c=changed: o.edit(wiki_page=c),
                        target={"type": "page", "url": old.url})
    for title in sorted(set(pages) - {p["title"] for p in wanted}):
        plan.add("extra", f"page {title}")


def defer_rules(state, course, ids, name, rules, old=None):
    """Queue a group's rules to be set after every assignment is in place.

    Canvas refuses a drop rule on a group with fewer assignments than it drops.
    """
    def set_rules(name=name, rules=rules):
        course.get_assignment_group(ids[name]).edit(rules=rules)
    state.setdefault("late_steps", []).append(
        (f"group {name} rules", {"rules": rules}, set_rules,
         None if old is None else {"rules": getattr(old, "rules", None)},
         None if old is None else {"type": "assignment_group", "id": old.id}))


def plan_groups(plan, course, config, state):
    existing = {g.name: g for g in course.get_assignment_groups()}
    ids = state.setdefault("group_ids", {n: g.id for n, g in existing.items()})
    for position, group in enumerate(config.get("assignment_groups", []), start=1):
        name = group["name"]
        want = {"group_weight": group.get("weight", 0), "position": position}
        if "rules" in group:
            want["rules"] = group["rules"]
        old = existing.get(name)
        if old is None:
            now = {k: v for k, v in want.items() if k != "rules"}

            def create(name=name, now=now):
                ids[name] = course.create_assignment_group(name=name, **now).id
            plan.add("create", f"group {name}", now, create)
            if "rules" in want:
                defer_rules(state, course, ids, name, want["rules"])
            continue
        changed = {}
        for field, value in want.items():
            have = getattr(old, field, None)
            if field == "rules":
                have = {k: v for k, v in (have or {}).items() if v not in (None, [], 0)}
                value = {k: v for k, v in value.items() if v not in (None, [], 0)}
            if not same(field, value, have):
                changed[field] = value
        if "rules" in changed:
            defer_rules(state, course, ids, name, changed.pop("rules"), old)
        if changed:
            plan.update(f"group {name}", changed, old,
                        lambda o=old, c=changed: o.edit(**c),
                        target={"type": "assignment_group", "id": old.id})
    for name in sorted(set(existing) - {g["name"] for g in config.get("assignment_groups", [])}):
        plan.add("extra", f"group {name}")


def to_api(fields):
    out = {}
    for field, value in fields.items():
        out[field] = value.isoformat() if isinstance(value, dt.datetime) else value
    out["notify_of_update"] = False
    return out


def plan_assignments(plan, course, config, state):
    existing = {}
    # Stored dates: by default Canvas lays the caller's own section overrides over them
    # (the most lenient), which would show a change on every run.
    for a in course.get_assignments(override_assignment_dates=False):
        if a.name in existing:
            raise ValueError(f"Canvas has more than one assignment named {a.name!r}")
        existing[a.name] = a
    ids = state.setdefault("assignment_ids", {n: a.id for n, a in existing.items()})
    group_ids = state["group_ids"]
    made = state.setdefault("assignments_made", {})
    not_synced = ("name", "group", "published", "create", "section_dates")
    for item in config.get("assignments", []):
        name = item["name"]
        want = {k: v for k, v in item.items() if k not in not_synced}
        old = existing.get(name)
        if old is None and item.get("create") is False:
            plan.add("missing", f"assignment {name} (made elsewhere; not created here)")
            continue
        if old is None:
            create = {"name": name, "published": bool(item.get("published", False)), **want}
            label = f"assignment {name}"

            def do(create=create, group=item.get("group"), name=name):
                body = dict(create)
                if group is not None:
                    body["assignment_group_id"] = group_ids[group]
                made[name] = course.create_assignment(to_api(body))
                ids[name] = made[name].id
            shown = {k: v for k, v in create.items() if k != "description"}
            if "group" in item:
                shown["group"] = item["group"]
            plan.add("create", label, shown, do)
            plan_new_overrides(plan, name, item.get("section_dates", []), made)
            continue
        changed = diff(want, old, ASSIGNMENT_FIELDS)
        if "group" in item:
            gid = group_ids.get(item["group"])
            if gid is None or gid != old.assignment_group_id:
                changed["group"] = item["group"]
        if item.get("published") and not old.published:
            changed["published"] = True
        if changed:
            def edit(old=old, changed=changed):
                body = {k: v for k, v in changed.items() if k != "group"}
                if "group" in changed:
                    body["assignment_group_id"] = group_ids[changed["group"]]
                old.edit(assignment=to_api(body))
            # The old group is the Canvas ID; the plan names the desired group.
            previous = {"group": old.assignment_group_id} if "group" in changed else {}
            if "grading_type" in changed:
                # Canvas can reset both fields when the grading type changes,
                # even if they were absent from the write itself.
                previous.update({field: getattr(old, field, None)
                                 for field in ("points_possible", "submission_types")})
            plan.update(f"assignment {name}", changed, old, edit, previous=previous,
                        target={"type": "assignment", "id": old.id})
        plan_existing_overrides(plan, course, old, item.get("section_dates", []),
                                config.get("sections", []))


def override_body(times):
    """An override's time fields, as the API takes them."""
    return {field: value.isoformat() for field, value in times.items() if field in TIME_FIELDS}


def plan_new_overrides(plan, name, section_dates, made):
    """One override per section on an assignment this run creates."""
    for entry in section_dates:
        body = {"course_section_id": entry["section_id"], **override_body(entry)}

        def create(name=name, body=body):
            made[name].create_override(assignment_override=body)
        times = {k: v for k, v in entry.items() if k in TIME_FIELDS}
        plan.add("create", f"override {name} / section {entry['section']}", times, create)


def read_section_override(course, section_id, assignment):
    """The one override of `assignment` for a section, or None.

    GET /sections/:id/assignments/:id/override returns only that section's
    override, never an ad hoc one, which would name students.
    """
    from canvasapi.exceptions import ResourceDoesNotExist
    from canvasapi.section import Section

    section = Section(course._requester, {"id": section_id, "course_id": course.id})
    try:
        override = section.get_assignment_override(assignment.id)
    except ResourceDoesNotExist:
        return None
    return override   # canvasapi copies course_id from the section onto it


def plan_existing_overrides(plan, course, assignment, section_dates, sections):
    """Create or correct each section's override on an assignment Canvas has.

    A listed section's override that the file no longer asks for, as when the
    sections' times come to agree, is reported as extra and left alone:
    it still sets that section's times, so the report must show it.
    """
    wanted = {entry["section_id"] for entry in section_dates}
    for section in sections:
        unwanted = section["id"] not in wanted
        if unwanted and read_section_override(course, section["id"], assignment) is not None:
            plan.add("extra", f"override {assignment.name} / section {section['name']}")
    for entry in section_dates:
        label = f"override {assignment.name} / section {entry['section']}"
        times = {k: v for k, v in entry.items() if k in TIME_FIELDS}
        old = read_section_override(course, entry["section_id"], assignment)
        if old is None:
            body = {"course_section_id": entry["section_id"], **override_body(times)}
            plan.add("create", label, times,
                     lambda a=assignment, b=body: a.create_override(assignment_override=b))
            continue
        changed = {f: v for f, v in times.items() if not same(f, v, getattr(old, f, None))}
        if not changed:
            continue
        # Canvas clears any time an override update leaves out, so send back the rest.
        body = {f: getattr(old, f, None) for f in TIME_FIELDS}
        body.update(override_body(times))
        plan.update(label, changed, old,
                    lambda o=old, b=body: o.edit(assignment_override=b),
                    target={"type": "section_override", "id": getattr(old, "id", None),
                            "assignment_id": assignment.id, "section_id": entry["section_id"]})


def read_section(course, section_id):
    """A section's fields by ID, with no include[], so no enrollments come back."""
    response = course._requester.request("GET", f"sections/{section_id}")
    return response.json()


def check_sections(course, sections):
    """Stop before planning when a listed section is not in this course.

    The per-section override GET answers 404 both for "no override" and for a
    section that is not there, so a mistyped ID would otherwise plan a create
    that only fails under --apply, after earlier steps have written.
    """
    from canvasapi.exceptions import ResourceDoesNotExist

    for section in sections:
        try:
            found = read_section(course, section["id"])
        except ResourceDoesNotExist:
            found = {}
        elsewhere = found.get("course_id") != course.id
        if elsewhere:
            raise ValueError(f"section {section['name']} ({section['id']}) is not in course {course.id}")


def plan_modules(plan, course, config, state):
    existing = {}
    items_by_module = {}
    for module in course.get_modules():
        existing[module.name] = module
        items_by_module[module.name] = list(module.get_module_items())
    urls_elsewhere = {}
    for name, items in items_by_module.items():
        for it in items:
            url = getattr(it, "external_url", None)
            if url:
                urls_elsewhere.setdefault(url, name)
    wanted = config.get("modules", [])
    for position, module in enumerate(wanted, start=1):
        name = module["name"]
        old = existing.get(name)
        holder = {"module": old}
        if old is None:
            body = {"name": name, "position": position}

            def create(body=body, holder=holder):
                holder["module"] = course.create_module(module=body)
            plan.add("create", f"module {name}", {"position": position}, create)
        else:
            if getattr(old, "position", position) != position:
                plan.update(f"module {name}", {"position": position}, old,
                            lambda o=old, p=position: o.edit(module={"position": p}),
                            target={"type": "module", "id": old.id})
        have = {it.title: it for it in items_by_module.get(name, [])}
        for index, item in enumerate(module.get("items", []), start=1):
            plan_item(plan, name, holder, have.get(item["title"]), item, index,
                      urls_elsewhere, state)
        for title in sorted(set(have) - {i["title"] for i in module.get("items", [])}):
            plan.add("extra", f"item {name} / {title}")
    for name in sorted(set(existing) - {m["name"] for m in wanted}):
        plan.add("extra", f"module {name}")


def plan_item(plan, module_name, holder, old, item, position, urls_elsewhere, state):
    kind = item["type"]
    label = f"item {module_name} / {item['title']}"
    want = {"title": item["title"], "indent": item.get("indent", 0)}
    if kind == "ExternalUrl":
        want["external_url"] = item["url"]
        want["new_tab"] = item.get("new_tab", True)
    if old is not None:
        changed = {f: v for f, v in want.items() if getattr(old, f, None) != v}
        if item.get("published") and not getattr(old, "published", False):
            changed["published"] = True
        if changed:
            plan.remember(changed, old, target={
                "type": "module_item", "id": getattr(old, "id", None),
                "module_id": getattr(holder["module"], "id", None),
            })
            plan.add("update", label, changed, lambda o=old, c=changed: o.edit(module_item=c))
        return
    if kind == "ExternalUrl" and item["url"] in urls_elsewhere \
            and urls_elsewhere[item["url"]] != module_name:
        plan.add("skip", f"{label} (already linked in {urls_elsewhere[item['url']]})")
        return
    if kind == "Assignment" and item["title"] not in state["assignment_ids"] \
            and not any(s[1] == f"assignment {item['title']}" and s[0] == "create"
                        for s in plan.steps):
        plan.add("skip", f"{label} (no such assignment in Canvas yet)")
        return

    def create():
        body = {"type": kind, "position": position, **want}
        if kind == "Assignment":
            body["content_id"] = state["assignment_ids"][item["title"]]
        elif kind == "Page":
            body["page_url"] = state["pages"][item["title"]].url
        made = holder["module"].create_module_item(module_item=body)
        # Canvas publishes some new items; keep them as the file says.
        if kind in ("SubHeader", "ExternalUrl") and \
                getattr(made, "published", False) != bool(item.get("published", False)):
            made.edit(module_item={"published": bool(item.get("published", False))})
    plan.add("create", label, {"type": kind, "position": position}, create)


def plan_course(course, config):
    plan, state = Plan(), {}
    check_sections(course, config.get("sections", []))
    # Pages first: default_view "wiki" needs the front page to exist already.
    plan_pages(plan, course, config, state)
    plan_settings(plan, course, config.get("settings"))
    plan_groups(plan, course, config, state)
    plan_assignments(plan, course, config, state)
    plan_modules(plan, course, config, state)
    for label, fields, action, previous, target in state.get("late_steps", []):
        plan.add("late", label, fields, action, previous=previous, target=target)
    return plan


def backup_value(value):
    if isinstance(value, dt.datetime):
        return value.isoformat()
    raise TypeError(f"Cannot save previous value of type {type(value).__name__}")


def save_backup(plans):
    """Save the earlier values before any course is updated, in a private file."""
    backup = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8",
                                         prefix="canvas-setup-before-", suffix=".json",
                                         delete=False)
    try:
        with backup:
            json.dump([{"course_id": course_id, "steps": plan.backup()}
                       for course_id, _, plan in plans], backup, indent=2, default=backup_value)
            backup.write("\n")
    except BaseException:
        Path(backup.name).unlink(missing_ok=True)
        raise
    return backup.name


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("config", help="the course's setup YAML file")
    parser.add_argument("--apply", action="store_true", help="write to Canvas")
    parser.add_argument("--course", type=int, action="append",
                        help="only this course ID (repeatable); default every course in the file")
    parser.add_argument("--keychain-service", default="canvas-token")
    parser.add_argument("--check", action="store_true",
                        help="only read the file and its dates and stop on an error; no Canvas call")
    args = parser.parse_args(argv)

    config = yaml.safe_load(Path(args.config).read_text())
    dates = load_dates(config.get("dates_from"), Path(args.config).resolve().parent)
    courses = list(course_configs(config, dates))
    if args.course:
        unknown = set(args.course) - {cid for cid, _ in courses}
        if unknown:
            sys.exit(f"Not in the file: {sorted(unknown)}")
        courses = [(cid, c) for cid, c in courses if cid in args.course]
    if args.check:
        print(f"{args.config}: {len(courses)} course(s) read; every name and date resolves.")
        return

    canvas = connect(config["url"], args.keychain_service, write=args.apply)
    plans = []
    for course_id, course_config in courses:
        # syllabus_body is course content, not student data; Canvas omits it unless asked.
        course = canvas.get_course(course_id, include=["syllabus_body"])
        print(f"\nCourse: {course.name} ({course.id})")
        plan = plan_course(course, course_config)
        plan.report()
        plans.append((course_id, course_config, plan))
    if args.apply:
        print(f"\nSaved previous values: {save_backup(plans)}", flush=True)
        for course_id, course_config, plan in plans:
            print(f"\nApplying course {course_id}:")
            plan.apply()
            # Re-read the course, not the old objects captured by the plan.
            course = canvas.get_course(course_id, include=["syllabus_body"])
            remaining = plan_course(course, course_config)
            if any(kind != "extra" for kind, *_ in remaining.steps):
                print("  Remaining plan:")
                remaining.report()
                sys.exit(f"Course {course_id}: apply did not converge")
            print("  Applied and verified.")
    else:
        print("\nDry run: nothing was written. Re-run with --apply to write.")


if __name__ == "__main__":
    main()
