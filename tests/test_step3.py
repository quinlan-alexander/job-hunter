"""
Offline tests for step 3 (cert check) and the API retry. No real API requests are used.

Run from the job-hunter folder:   python -m unittest discover tests
"""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import requests
from docx import Document

import cert_check
import database
import jobs_api
import matching
from certs import CERTS
from skills import SKILLS
from app_helpers import click, open_app

SAMPLE_TEXT = (Path(__file__).parent / "sample_response.json").read_text()
SAMPLE = json.loads(SAMPLE_TEXT)


def sample_job(index):
    return jobs_api.clean_job(SAMPLE["data"]["jobs"][index])


def fake_api_response():
    response = mock.Mock(status_code=200, text=SAMPLE_TEXT)
    response.json.return_value = json.loads(SAMPLE_TEXT)
    return response


class CertListTests(unittest.TestCase):

    def test_every_cert_skill_exists_in_skills_py(self):
        for cert_name, cert in CERTS.items():
            for skill in cert["skills"]:
                self.assertIn(skill, SKILLS, f"{cert_name} lists '{skill}', which isn't in skills.py")


class CertCheckTests(unittest.TestCase):
    # Sample job 1: must-haves Python, SQL, Snowflake, ETL; nice-to-haves dbt, Airflow

    def test_scores_before_and_after_a_cert(self):
        my_skills = {"Python", "SQL"}
        before = matching.match_job(sample_job(0), my_skills, 3.8)["score"]
        self.assertEqual(before, 40)  # 2 of 4 must-haves = 4 of 10 points
        # SnowPro adds Snowflake, a must-have (+2 points)
        self.assertEqual(cert_check.score_with_cert(sample_job(0), my_skills, 3.8, "SnowPro Core (Snowflake)"), 60)
        # dbt adds dbt, a nice-to-have (+1 point)
        self.assertEqual(cert_check.score_with_cert(sample_job(0), my_skills, 3.8,
                                                    "dbt Analytics Engineering (dbt Labs)"), 50)

    def test_finds_cert_names_in_a_posting(self):
        job = sample_job(1)
        job["description"] = "Microsoft Certified: Fabric Data Engineer Associate (DP-700) preferred."
        self.assertTrue(cert_check.mentions_cert(job, "DP-700: Fabric Data Engineer (Microsoft)"))
        self.assertFalse(cert_check.mentions_cert(job, "DP-600: Fabric Analytics Engineer (Microsoft)"))

    def test_a_job_title_alone_is_not_a_cert_mention(self):
        job = sample_job(1)
        job["description"] = "We are hiring a Power BI Data Analyst to build reports."
        self.assertFalse(cert_check.mentions_cert(job, "PL-300: Power BI Data Analyst (Microsoft)"))

    def test_compare_certs_ranks_the_most_helpful_first(self):
        rows = cert_check.compare_certs([sample_job(0), sample_job(1)], {"Python", "SQL", "ETL / data pipelines"}, 3.8)
        # Today: 3 of 4 must-haves = 6 of 10 = 60%. SnowPro adds Snowflake: 8 of 10 = 80%, past 70%
        self.assertEqual(rows[0]["Cert"], "SnowPro Core (Snowflake)")
        self.assertEqual(rows[0]["Pushed past 70%"], 1)
        self.assertEqual(len(rows), len(CERTS))


class RetryTests(unittest.TestCase):

    def test_a_slow_answer_is_retried_once(self):
        with mock.patch.dict(os.environ, {"JSEARCH_API_KEY": "test-key"}), \
             mock.patch("jobs_api.requests.get", side_effect=[requests.Timeout(), fake_api_response()]) as get:
            jobs, _ = jobs_api.search_jobs("data engineer", "Los Angeles, CA")
        self.assertEqual(get.call_count, 2)
        self.assertEqual(len(jobs), 2)

    def test_two_slow_answers_give_a_clear_message(self):
        with mock.patch.dict(os.environ, {"JSEARCH_API_KEY": "test-key"}), \
             mock.patch("jobs_api.requests.get", side_effect=[requests.Timeout(), requests.Timeout()]):
            with self.assertRaisesRegex(jobs_api.JobSearchError, "took too long"):
                jobs_api.search_jobs("data engineer", "Los Angeles, CA")


class AppTests(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.folder = Path(self.temp_dir.name)
        document = Document()
        document.add_paragraph("Python and SQL")
        document.save(self.folder / "resume.docx")
        self.patches = [
            mock.patch.object(database, "DB_PATH", self.folder / "test.db"),
            mock.patch.object(matching, "APP_FOLDER", self.folder),
            mock.patch("employer_jobs.search", return_value=([], 0)),
            mock.patch("matching.MIN_WORDS", 0),  # the sample postings are short, so don't hide them
            mock.patch.dict(os.environ, {"JSEARCH_API_KEY": "test-key"}),
        ]
        for patch in self.patches:
            patch.start()

    def tearDown(self):
        for patch in self.patches:
            patch.stop()
        self.temp_dir.cleanup()

    def test_picking_a_cert_adds_before_and_after_columns(self):
        with mock.patch("jobs_api.requests.get", return_value=fake_api_response()):
            app = open_app()
            click(app, "Search")
            cert_box = next(box for box in app.selectbox if box.label == "What if I had this cert?")
            cert_box.select("SnowPro Core (Snowflake)").run()
        self.assertFalse(app.exception)

        table = app.dataframe[0].value
        self.assertIn("With cert", table.columns)
        self.assertEqual(table["Match"].iloc[0], 40)
        self.assertEqual(table["With cert"].iloc[0], 60)
        self.assertEqual(table["Gain"].iloc[0], 20)
        self.assertTrue(any("SnowPro Core" in info.value for info in app.info))
        page_text = " ".join(str(element.value) for element in app.markdown)
        self.assertIn("With SnowPro Core (Snowflake):** 60% (+20)", page_text)


if __name__ == "__main__":
    unittest.main()
