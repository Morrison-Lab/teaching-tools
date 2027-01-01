"""A small in-memory Canvas behind requests.Session, for tests that run a script's
main() through the real canvasapi. No network.

It answers the course-content paths generically (list, create, read, update,
delete) and records every request in `calls`, so a test sees what would have
been sent. Unlike Canvas it validates almost nothing.
"""

import json
import re
from unittest import mock
from urllib.parse import urlsplit

import requests

HOST = "https://example.instructure.com"
UPLOADS = "https://uploads.example.com/put"


class FakeCanvas:
    def __init__(self):
        self.calls = []    # (method, path, params)
        self.store = {     # collection path -> its items
            "courses": [{"id": 1, "name": "Test course", "default_view": "modules",
                         "syllabus_body": "", "apply_assignment_group_weights": False}],
            "sections": [{"id": 71, "course_id": 1, "name": "A"},
                         {"id": 72, "course_id": 1, "name": "B"}],
            "courses/1/folders": [{"id": 5, "full_name": "course files", "name": "course files"}],
        }
        self.next_id = 1000

    def writes(self):
        return [c for c in self.calls if c[0] != "GET"]

    def session_request(self, method, url, headers=None, params=None, data=None, **kwargs):
        method = method.upper()
        params = list(params or data or [])
        if url == UPLOADS:
            assert "Authorization" not in (headers or {}), "token sent to the upload host"
            self.calls.append((method, url, params))
            return reply({"id": self.new_id(), "url": "https://example.com/f"})
        path = urlsplit(url).path.removeprefix("/api/v1/")
        self.calls.append((method, path, params))
        return self.answer(method, path, params)

    def new_id(self):
        self.next_id += 1
        return self.next_id

    def answer(self, method, path, params):
        parent, _, last = path.rpartition("/")
        fields = {re.sub(r".*\[(\w+)\]$", r"\1", k): v for k, v in params}
        # Canvas returns typed booleans and nested drop rules in its JSON,
        # rather than echoing their form-encoded representations.
        for field in ("new_tab", "published", "front_page", "apply_assignment_group_weights"):
            if fields.get(field) in ("true", "false"):
                fields[field] = fields[field] == "true"
        rules = {}
        for key, value in params:
            match = re.fullmatch(r"rules\[(\w+)\]", key)
            if match:
                field = match.group(1)
                rules[field] = int(value)
                fields.pop(field, None)
        if rules:
            fields["rules"] = rules
        if last == "override":
            _, section, _, assignment, _ = path.split("/")
            found = [o for o in self.store.get(f"courses/1/assignments/{assignment}/overrides", [])
                     if str(o["course_section_id"]) == section]
            return reply(found[0]) if found else reply({"message": "not found"}, 404)
        if re.fullmatch(r"folders/\d+/files", path) and method == "POST":
            return reply({"upload_url": UPLOADS, "upload_params": {"key": "k"}})
        if last.isdigit() or parent.endswith("/pages"):
            items = self.store.get(parent, [])
            found = next((i for i in items if str(i.get("url", i["id"])) == last
                          or str(i["id"]) == last), None)
            if method == "DELETE":
                items.remove(found)
            elif found is None:
                found = {"id": int(last)}   # an uploaded file
            elif method == "PUT":
                found.update(fields)
            return reply(found)
        if method == "POST":
            made = {"id": self.new_id(), "published": False, **fields}
            # Canvas names the parent: a module item's module_id, an override's assignment_id.
            owner, _, owner_id = parent.rpartition("/")
            if owner_id.isdigit():
                made[owner.rpartition("/")[2].removesuffix("s") + "_id"] = int(owner_id)
            if last == "pages":
                made["url"] = made["title"].lower().replace(" ", "-")
            if last == "folders":
                made["full_name"] = f"course files/{made['name']}"
            self.store.setdefault(path, []).append(made)
            return reply(made)
        return reply(self.store.get(path, []))


def reply(body, status=200):
    response = requests.Response()
    response.status_code = status
    response._content = json.dumps(body).encode()
    return response


def patched(canvas):
    """Route every requests.Session call to `canvas`, with a stand-in token."""
    def request(self, method, url, **kwargs):
        return canvas.session_request(method, url, **kwargs)
    return mock.patch.multiple(requests.Session, request=request), \
        mock.patch.dict("os.environ", {"CANVAS_TOKEN": "not-a-token"})
