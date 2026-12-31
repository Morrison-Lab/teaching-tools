"""What the Canvas scripts share: the token, a guarded client, and folder lookup.

`connect()` returns a canvasapi `Canvas` whose every request passes a guard
before it is sent:

- only the course-content endpoints in ENDPOINTS are allowed, so a request
  for a roster, submission or grade stops the run instead of being sent
  (AGENTS.md, "Student records");
- an `include[]` value is refused unless ALLOWED_INCLUDES names it, and so is
  any parameter that takes a student's or user's ID;
- calendar events are read only for a course, not for a person;
- a request that writes is refused unless the script was run with --apply.

A script that needs another endpoint adds it to ENDPOINTS, after checking
canvas/README.md that it returns no student record. The guard cannot tell
whose folder `folders/N/files` is, so scripts reach a folder only through
its course (find_folder).
"""

import os
import re
import subprocess
import sys
from urllib.parse import parse_qsl, urlsplit

READ, CREATE, UPDATE, DELETE = "GET", "POST", "PUT", "DELETE"

# Path under /api/v1/ (N is a numeric ID, SLUG a page's name) and the methods allowed on it.
ENDPOINTS = {
    "courses/N": {READ, UPDATE},
    "courses/N/assignment_groups": {READ, CREATE},
    "courses/N/assignment_groups/N": {READ, UPDATE},
    "courses/N/assignments": {READ, CREATE},
    "courses/N/assignments/N": {UPDATE},
    # Never read: an assignment's overrides can name students.
    "courses/N/assignments/N/overrides": {CREATE},
    "courses/N/assignments/N/overrides/N": {UPDATE},
    # One section's override, which names no student (canvas/README.md).
    "sections/N/assignments/N/override": {READ},
    "sections/N": {READ},
    "courses/N/pages": {READ, CREATE},
    "courses/N/pages/SLUG": {READ, UPDATE},
    "courses/N/modules": {READ, CREATE},
    "courses/N/modules/N": {READ, UPDATE},
    "courses/N/modules/N/items": {READ, CREATE},
    "courses/N/modules/N/items/N": {UPDATE},
    "courses/N/folders": {READ, CREATE},
    "folders/N/files": {READ, CREATE},
    "courses/N/files/N": {READ},
    "files/N": {UPDATE},
    "calendar_events": {READ, CREATE},
    "calendar_events/N": {UPDATE, DELETE},
}
ALLOWED_INCLUDES = {("courses/N", "syllabus_body")}   # course content

_SHAPES = [
    (shape, re.compile(re.escape(shape).replace("N", r"\d+").replace("SLUG", r"[^/]+")), methods)
    for shape, methods in ENDPOINTS.items()
]
# A parameter that picks out a person, at any nesting: student_id, as_user_id,
# assignment_override[student_ids][]. Not grade_group_students_individually.
_PERSON = re.compile(r"(?:^|[\[_])(?:student|user)_ids?(?:$|[\[\]])")


class RefusedRequest(RuntimeError):
    """A request the guard stopped before it was sent."""


def check_request(method, path, params=(), write=False):
    """Raise RefusedRequest unless this call is allowed.

    `path` is relative to /api/v1/ and may carry a query string, as the
    next-page links do; `params` are (name, value) pairs.
    """
    parts = urlsplit(path)
    allowed = next(((shape, methods) for shape, pattern, methods in _SHAPES
                    if pattern.fullmatch(parts.path)), None)
    if allowed is None or method not in allowed[1]:
        raise RefusedRequest(
            f"{method} {parts.path} is not a course-content request listed in canvas/_common.py")
    shape = allowed[0]
    pairs = [*parse_qsl(parts.query, keep_blank_values=True), *params]
    for name, value in pairs:
        if name.split("[")[0] == "include":
            if (shape, value) not in ALLOWED_INCLUDES:
                raise RefusedRequest(f"include {value!r} is not allowed on {parts.path}")
        elif _PERSON.search(name):
            raise RefusedRequest(f"the parameter {name!r} can name a student")
    if (method, shape) == (READ, "calendar_events"):
        contexts = [v for n, v in pairs if n.split("[")[0] == "context_codes"]
        if not contexts or not all(re.fullmatch(r"course_\d+", str(v)) for v in contexts):
            raise RefusedRequest("calendar events are read only by course: context_codes[]=course_N")
    if method != READ and not write:
        raise RefusedRequest(f"{method} {parts.path} would write to Canvas; this is a dry run")


REQUEST_TIMEOUT = (10, 60)  # (connect, read) seconds for Canvas HTTP calls


def connect(url, service="canvas-token", write=False):
    """A Canvas client for `url` that refuses what check_request() refuses.

    `write` is the script's --apply flag.
    """
    from canvasapi import Canvas
    from canvasapi.requester import Requester

    class GuardedRequester(Requester):
        def request(self, method, endpoint=None, headers=None, use_auth=True,
                    _url=None, _kwargs=None, json=False, **kwargs):
            if _url is None:
                check_request(method, endpoint, [*(_kwargs or []), *kwargs.items()], write)
            elif use_auth or method != CREATE or not write:
                # The one other call: the second half of a file upload, which
                # goes to the address Canvas gives for it, without the token.
                raise RefusedRequest(f"{method} {_url} is outside the Canvas REST API")
            return super().request(method, endpoint, headers=headers, use_auth=use_auth,
                                   _url=_url, _kwargs=_kwargs, json=json, **kwargs)

    canvas = Canvas(url, get_token(service))
    # canvasapi has no public way to choose the requester. Every object it
    # returns shares this one, so replacing it covers them all.
    plain = canvas._Canvas__requester
    guarded = GuardedRequester(plain.original_url, plain.access_token)
    original_request = guarded._session.request

    def timed_request(method, target_url, **req_kwargs):
        req_kwargs.setdefault("timeout", REQUEST_TIMEOUT)
        return original_request(method, target_url, **req_kwargs)

    guarded._session.request = timed_request
    canvas._Canvas__requester = guarded
    return canvas


def get_token(service):
    """The Canvas token: CANVAS_TOKEN if set, else the system keyring's item `service`.

    macOS: the login keychain. Elsewhere: the `keyring` package, which reads
    the Secret Service keyring on Linux. The token is never printed.
    """
    token = os.environ.get("CANVAS_TOKEN")
    if token:
        return token.strip()
    if sys.platform == "darwin":
        return keychain_token(service)
    return keyring_token(service)


def keychain_token(service):
    result = subprocess.run(
        ["security", "find-generic-password", "-s", service, "-w"],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        sys.exit(f"No keychain item named {service!r}; see canvas/README.md.")
    return result.stdout.strip()


def keyring_token(service):
    try:
        import keyring
        import keyring.backends.fail
        import keyring.errors
    except ImportError:
        sys.exit("Install the `keyring` package so the script can read the Canvas token.")
    if isinstance(keyring.get_keyring(), keyring.backends.fail.Keyring):
        sys.exit("This machine has no keyring that Python can read (common over SSH). "
                 "Run the script from a desktop session.")
    try:
        # No username: the first item stored under this service name.
        found = keyring.get_credential(service, None)
    except keyring.errors.KeyringError as error:
        # The type only: a backend's message is not ours to vouch for.
        sys.exit(f"Could not read the system keyring ({type(error).__name__}); is it unlocked?")
    if found is None or not found.password:
        sys.exit(f"No keyring item named {service!r}; store it with "
                 f"`keyring set {service} <any name>`.")
    return found.password.strip()


def find_folder(course, path):
    """The course folder at `path` (relative to the course's root), or None."""
    full = "course files" + (f"/{path.strip('/')}" if path.strip("/") else "")
    for folder in course.get_folders():
        if folder.full_name == full:
            return folder
    return None
