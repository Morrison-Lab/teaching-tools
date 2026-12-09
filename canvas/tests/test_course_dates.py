"""Self-test for course_dates.py and the scripts that use it; no network.

Run: python3 canvas/tests/test_course_dates.py
"""

import datetime as dt
import sys
import tempfile
import unittest
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import course_dates as cd  # noqa: E402
import setup_course as sc  # noqa: E402
import sync_assignments as sa  # noqa: E402

PT = ZoneInfo("America/Los_Angeles")
DATES = {
    "worksheet-1": dt.date(2027, 1, 6),
    "worksheet-10": dt.date(2027, 1, 27),
    "homework-1-due": dt.date(2027, 1, 15),
    "midterm-1": dt.date(2027, 1, 29),
}


class FillTest(unittest.TestCase):
    def test_hyphenated_keys_are_not_read_as_offsets(self):
        self.assertEqual(cd.fill_dates("{{date.worksheet-10}}T09:50", DATES), "2027-01-27T09:50")
        self.assertEqual(cd.fill_dates("{{date.worksheet-1}}", DATES), "2027-01-06")

    def test_offsets(self):
        self.assertEqual(cd.fill_dates("{{date.homework-1-due + 2 days}}", DATES), "2027-01-17")
        self.assertEqual(cd.fill_dates("{{ date.homework-1-due - 7 days }}", DATES), "2027-01-08")

    def test_text_styles(self):
        self.assertEqual(cd.fill_dates("{{date.midterm-1 | long}}", DATES), "Friday, January 29")
        self.assertEqual(cd.fill_dates("{{date.midterm-1 + 3 days | short}}", DATES), "Monday, Feb 1")

    def test_nested_and_untouched(self):
        value = {"a": ["{{date.midterm-1}}", 3], "b": "{{section}}"}
        self.assertEqual(cd.fill_dates(value, DATES), {"a": ["2027-01-29", 3], "b": "{{section}}"})

    def test_unknown_or_unreadable_key_refused(self):
        with self.assertRaises(ValueError):
            cd.fill_dates("{{date.worksheet-2}}", DATES)
        with self.assertRaises(ValueError):
            cd.fill_dates("{{date.homework-1-due+2}}", DATES)  # an offset needs spaces and "days"

    def test_load_from_path_and_refusals(self):
        with tempfile.TemporaryDirectory() as d:
            Path(d, "dates.yml").write_text("dates:\n  midterm-1: 2027-01-29\n")
            self.assertEqual(cd.load_dates("dates.yml", d), {"midterm-1": dt.date(2027, 1, 29)})
            Path(d, "bad.yml").write_text("dates:\n  midterm-1: 2027-01-29T10:00\n")
            with self.assertRaises(ValueError):
                cd.load_dates("bad.yml", d)
        with self.assertRaises(ValueError):
            cd.load_dates("http://example.org/dates.yml", ".")
        self.assertEqual(cd.load_dates(None, "."), {})


class SetupCourseTest(unittest.TestCase):
    def test_dates_fill_the_file_and_the_course_vars(self):
        config = {
            "url": "https://example.instructure.com",
            "dates_from": "ignored here",
            "courses": [{"id": 1, "vars": {"class_end": "09:50", "final": "{{date.midterm-1}}T10:30"}}],
            "assignment_groups": [{"name": "Exams", "weight": 100}],
            "assignments": [
                {"name": "Midterm 1", "group": "Exams", "due_at": "{{date.midterm-1}}T{{class_end}}"},
                {"name": "Final", "group": "Exams", "due_at": "{{final}}"},
            ],
        }
        (cid, filled), = sc.course_configs(config, DATES)
        self.assertEqual(filled["assignments"][0]["due_at"], dt.datetime(2027, 1, 29, 9, 50, tzinfo=PT))
        self.assertEqual(filled["assignments"][1]["due_at"], dt.datetime(2027, 1, 29, 10, 30, tzinfo=PT))
        self.assertNotIn("dates_from", filled)


class SyncAssignmentsTest(unittest.TestCase):
    def test_front_matter_dates_and_timezone(self):
        with tempfile.TemporaryDirectory() as d:
            Path(d, "dates.yml").write_text("dates:\n  homework-1-due: 2027-01-15\n  homework-1-release: 2027-01-08\n")
            Path(d, "canvas.yml").write_text(
                "url: https://example.instructure.com\ncourse_id: 1\n"
                "timezone: America/Los_Angeles\ndates_from: dates.yml\nfiles: [hw1.qmd]\n")
            Path(d, "hw1.qmd").write_text(
                '---\ntitle: "Homework 1"\ncanvas:\n'
                '  unlock_at: "{{date.homework-1-release}}T17:00"\n'
                '  due_at: "{{date.homework-1-due}}T22:00"\n'
                '  lock_at: "{{date.homework-1-due + 2 days}}T22:00"\n---\n')
            _, (item,) = sa.wanted_assignments(Path(d, "canvas.yml"))
        utc = dt.timezone.utc
        self.assertEqual(item["unlock_at"], dt.datetime(2027, 1, 9, 1, 0, tzinfo=utc))
        self.assertEqual(item["due_at"], dt.datetime(2027, 1, 16, 6, 0, tzinfo=utc))
        self.assertEqual(item["lock_at"], dt.datetime(2027, 1, 18, 6, 0, tzinfo=utc))

    def test_naive_time_refused_without_timezone(self):
        with self.assertRaises(ValueError):
            sa.parse_time("2027-01-15T22:00")


if __name__ == "__main__":
    unittest.main()
