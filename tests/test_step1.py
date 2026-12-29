"""
Offline tests for step 1. They use a fake API response, so they never spend a real request.

Run from the job-hunter folder:   python -m unittest discover -s tests -t .
"""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock


import database
import jobs_api
from app_helpers import click, open_app

SAMPLE_TEXT = (Path(__file__).parent / "sample_response.json").read_text()


def fake_api_response():
    response = mock.Mock(status_code=200, text=SAMPLE_TEXT)
    response.json.return_value = json.loads(SAMPLE_TEXT)
    return response


class CleaningTests(unittest.TestCase):

    def test_finds_jobs_in_either_response_shape(self):
        sample = json.loads(SAMPLE_TEXT)
        self.assertEqual(len(jobs_api.extract_job_list(sample)), 2)  # data = {"jobs": [...], "cursor": ...}
        flat = {"data": sample["data"]["jobs"]}
        self.assertEqual(len(jobs_api.extract_job_list(flat)), 2)  # data = [...]
        self.assertEqual(jobs_api.extract_job_list({"status": "OK"}), [])

    def test_full_job_is_cleaned(self):
        raw = json.loads(SAMPLE_TEXT)["data"]["jobs"][0]
        job = jobs_api.clean_job(raw)
        self.assertEqual(job["company"], "Example Data Co")
        self.assertEqual(job["location"], "Los Angeles, CA")
        self.assertEqual(job["required_tech"], ["Python", "SQL", "Snowflake"])
        self.assertEqual(job["preferred_tech"], ["dbt", "Airflow"])  # comma text becomes a list
        self.assertEqual(job["qualifications"][0], "3+ years writing SQL")

    def test_sparse_job_does_not_crash(self):
        raw = json.loads(SAMPLE_TEXT)["data"]["jobs"][1]
        job = jobs_api.clean_job(raw)
        self.assertEqual(job["location"], "Pasadena, CA")  # built from city + state
        self.assertEqual(job["qualifications"], [])
        self.assertEqual(job["salary_period"], "")
        self.assertTrue(job["is_remote"])


class PayTests(unittest.TestCase):

    def test_reads_pay_ranges_from_a_description(self):
        for text, expected in {
            "range for this role is $115,000 - $125,000 for": (115000, 125000, "YEAR"),
            "Competitive salary (base $135K-$200K), bonuses": (135000, 200000, "YEAR"),
            "salary range of $200K-275k based on": (200000, 275000, "YEAR"),
            "$147,000/year to $208,000/year + bonus": (147000, 208000, "YEAR"),
            "Pay: $45.50 – $60 per hour": (45.5, 60, "HOUR"),
            "over $185 billion in assets. Salary: $135,000 – $165,000": (135000, 165000, "YEAR"),
            "raised $5 to $10 million": (None, None, ""),
            "a $500 bonus": (None, None, ""),
        }.items():
            self.assertEqual(jobs_api.pay_in_text(text), expected, text)


class AppTests(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.patches = [
            mock.patch.object(database, "DB_PATH", Path(self.temp_dir.name) / "test.db"),
            mock.patch("employer_jobs.search", return_value=([], 0)),
            mock.patch("matching.MIN_WORDS", 0),  # the sample postings are short, so don't hide them
        ]
        for patch in self.patches:
            patch.start()

    def tearDown(self):
        for patch in self.patches:
            patch.stop()
        self.temp_dir.cleanup()

    def test_search_shows_jobs_and_reuses_saved_results(self):
        with mock.patch.dict(os.environ, {"JSEARCH_API_KEY": "test-key"}), \
             mock.patch("jobs_api.requests.get", return_value=fake_api_response()) as fake_get:
            app = open_app()
            self.assertFalse(app.exception)

            click(app, "Search")  # default titles: data engineer, analytics engineer
            self.assertFalse(app.exception)
            self.assertEqual(fake_get.call_count, 2)  # one request per title

            # Same job came back for both titles, so it appears once
            self.assertEqual(len(app.dataframe[0].value), 2)

            # Location went into the query and the radius was converted to km
            params = fake_get.call_args.kwargs["params"]
            self.assertIn("in Los Angeles, CA", params["query"])
            self.assertEqual(params["radius"], 40)
            self.assertEqual(params["date_posted"], "week")

            # Newest job's details show by default, with the salary formatted
            page_text = " ".join(str(element.value) for element in app.markdown)
            self.assertIn("120k", page_text)
            self.assertIn("Must-have tools", page_text)

            # Searching again within 12 hours reuses saved results: no new requests
            click(app, "Search")
            self.assertEqual(fake_get.call_count, 2)
            self.assertEqual(len(app.dataframe[0].value), 2)

        self.assertEqual(database.requests_used_this_month(), 2)

    def test_missing_key_shows_a_clear_message(self):
        with mock.patch.dict(os.environ, {"JSEARCH_API_KEY": ""}), \
             mock.patch("jobs_api.requests.get") as fake_get:
            app = open_app()
            click(app, "Search")
            self.assertFalse(app.exception)
            self.assertTrue(any("No API key" in error.value for error in app.error))
            fake_get.assert_not_called()


if __name__ == "__main__":
    unittest.main()
