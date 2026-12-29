"""
Offline tests for the morning search. The job API and employer sites are fakes, so no requests are used.

Run from the job-hunter folder:   python -m unittest discover tests
"""

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import database
import job_titles
import jobs_api
import morning
from app_helpers import open_app

SAMPLE_TEXT = (Path(__file__).parent / "sample_response.json").read_text()
JOBS = [jobs_api.clean_job(raw) for raw in json.loads(SAMPLE_TEXT)["data"]["jobs"]]
MONDAY = datetime(2027, 1, 4, 15, tzinfo=timezone.utc)  # 7 a.m. in Los Angeles


class MorningTests(unittest.TestCase):

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.api = mock.Mock(return_value=(JOBS, SAMPLE_TEXT))
        self.employers = mock.Mock(return_value=([{**JOBS[0], "job_id": "direct"}], 0))
        for patcher in (mock.patch.object(database, "DB_PATH", Path(temp.name) / "test.db"),
                        mock.patch("jobs_api.search_jobs", self.api),
                        mock.patch("employer_jobs.search", self.employers),
                        mock.patch.dict(os.environ, {"CI": ""}),
                        mock.patch("sys.argv", ["morning.py"]),
                        mock.patch("morning.datetime", mock.Mock(now=lambda zone: MONDAY))):
            patcher.start()
            self.addCleanup(patcher.stop)
        database.create_tables()

    def run_morning(self):
        """Return (what it printed, the error it ended with or None)."""
        printed, error = io.StringIO(), None
        with redirect_stdout(printed):
            try:
                morning.main()
            except SystemExit as stop:
                error = str(stop)
        return printed.getvalue(), error

    def test_schedule_fits_the_free_plan(self):
        self.assertEqual(morning.titles_for(date(2027, 1, 9)), [])  # a Saturday
        self.assertEqual({name for sets in job_titles.MORNING_SETS.values() for name in sets},
                         set(job_titles.TITLE_SETS))
        for month in range(1, 13):
            days = [date(2027, month, 1) + timedelta(days=n) for n in range(31)]
            used = sum(len(morning.titles_for(day)) for day in days if day.month == month)
            self.assertLess(used, 140)

    def test_looks_back_to_the_last_search(self):
        for hours, window in ((1, None), (24, "today"), (25.5, "today"), (48, "3days"), (72, "3days"), (96, "week")):
            self.assertEqual(morning.window_since(MONDAY - timedelta(hours=hours), MONDAY), window, hours)
        self.assertEqual(morning.window_since(None, MONDAY), "week")

    def test_searches_and_saves(self):
        printed, error = self.run_morning()
        self.assertIsNone(error)
        self.assertEqual([call.args[0] for call in self.api.call_args_list], morning.titles_for(MONDAY.date()))
        self.assertIn(f"{len(JOBS) + 1} new jobs saved", printed)
        self.assertEqual(self.employers.call_count, 1)

    def test_running_twice_uses_no_more_requests(self):
        with mock.patch.object(database, "now_utc", lambda: MONDAY.isoformat(timespec="seconds")):
            self.run_morning()
            used = self.api.call_count
            printed, _ = self.run_morning()
        self.assertEqual(self.api.call_count, used)
        self.assertIn("0 new jobs saved", printed)

    def test_dry_run_searches_nothing(self):
        with mock.patch("sys.argv", ["morning.py", "--dry-run"]):
            printed, error = self.run_morning()
        self.assertIsNone(error)
        self.assertIn("data engineer: posted within week", printed)
        self.assertEqual((self.api.call_count, self.employers.call_count), (0, 0))

    def test_stops_at_the_monthly_limit(self):
        with mock.patch.object(database, "requests_used_this_month", return_value=199):
            _, error = self.run_morning()
        self.assertEqual(self.api.call_count, 1)
        self.assertIn("monthly requests used up", error)

    def test_api_failure_is_reported_but_employer_jobs_are_still_saved(self):
        self.api.side_effect = jobs_api.JobSearchError("The API key was rejected.")
        _, error = self.run_morning()
        self.assertIn("rejected", error)
        self.assertEqual(self.api.call_count, 1)
        self.assertEqual([job["job_id"] for job in database.all_jobs()], ["direct"])

    def test_wont_run_on_github_without_the_online_database(self):
        with mock.patch.dict(os.environ, {"CI": "true"}):
            _, error = self.run_morning()
        self.assertIn("DATABASE_URL", error)
        self.assertEqual(self.api.call_count, 0)


class NewBadgeTests(unittest.TestCase):

    def test_cards_flag_jobs_found_in_the_last_day(self):
        now = datetime.now(timezone.utc)
        for hours, expected in ((2, True), (30, False)):
            found = (now - timedelta(hours=hours)).isoformat(timespec="seconds")
            with tempfile.TemporaryDirectory() as folder, \
                 mock.patch.object(database, "DB_PATH", Path(folder) / "test.db"), \
                 mock.patch("matching.MIN_WORDS", 0):
                database.create_tables()
                with mock.patch.object(database, "now_utc", return_value=found):
                    database.save_jobs(JOBS)
                app = open_app("Cards")
            self.assertFalse(app.exception)
            self.assertEqual(any("New today" in m.value for m in app.markdown), expected)


if __name__ == "__main__":
    unittest.main()
