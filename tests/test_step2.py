"""
Offline tests for step 2 (match scores). No real API requests are used.

Run from the job-hunter folder:   python -m unittest discover tests
"""

import json
import os
import tempfile
import time
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from docx import Document

import database
import jobs_api
import matching
from app_helpers import click, open_app

SAMPLE_TEXT = (Path(__file__).parent / "sample_response.json").read_text()
SAMPLE = json.loads(SAMPLE_TEXT)


def sample_job(index):
    return jobs_api.clean_job(SAMPLE["data"]["jobs"][index])


def fake_api_response():
    response = mock.Mock(status_code=200, text=SAMPLE_TEXT)
    response.json.return_value = json.loads(SAMPLE_TEXT)
    return response


def write_resume(folder, name, text):
    document = Document()
    document.add_paragraph(text)
    document.save(Path(folder) / name)


class FindSkillsTests(unittest.TestCase):

    def test_catches_different_spellings(self):
        found = matching.find_skills("Experience with PowerBI, T-SQL and Postgres")
        self.assertEqual(found, {"Power BI", "T-SQL", "SQL", "PostgreSQL"})

    def test_avoids_false_matches(self):
        self.assertEqual(matching.find_skills("Python, R, SQL"), {"Python", "R", "SQL"})
        self.assertEqual(matching.find_skills("Join our R&D team"), set())
        self.assertEqual(matching.find_skills("You will excel at teamwork"), set())
        self.assertEqual(matching.find_skills("JavaScript front end"), {"JavaScript"})  # not Java
        self.assertEqual(matching.find_skills("React quickly to change"), set())

    def test_knows_tools_the_first_version_missed(self):
        self.assertEqual(matching.find_skills("PLSQL, PL/SQL, Oracle Application Express (APEX), SSRS, Informatica"),
                         {"SQL", "PL/SQL", "Oracle", "Oracle APEX", "SSRS", "Informatica"})


class JobMatchTests(unittest.TestCase):

    def test_splits_must_haves_and_nice_to_haves(self):
        must, nice = matching.job_skills(sample_job(0))
        self.assertEqual(must, {"Python", "SQL", "Snowflake", "ETL / data pipelines"})
        self.assertEqual(nice, {"dbt", "Airflow"})

    def test_score_counts_must_haves_double(self):
        result = matching.match_job(sample_job(0), {"Python", "SQL", "Airflow"}, my_years=3.8)
        # must-haves: 2 of 4 (x2 = 4 of 8 points), nice-to-haves: 1 of 2 (1 of 2 points) -> 5 of 10
        self.assertEqual(result["score"], 50)
        self.assertEqual(result["missing_must"], ["ETL / data pipelines", "Snowflake"])
        self.assertEqual(result["missing_nice"], ["dbt"])

    def test_posting_with_no_skills_has_no_score(self):
        self.assertIsNone(matching.match_job(sample_job(1), {"Python"}, my_years=3.8)["score"])

    def test_short_posting_has_no_score_but_a_full_one_does(self):
        job = sample_job(1)
        job["description"] = "Uses SQL, Python and Snowflake."
        self.assertIsNone(matching.match_job(job, {"SQL"}, my_years=3.8)["score"])
        job["description"] += " We are a friendly team." * 25
        self.assertEqual(matching.match_job(job, {"SQL"}, my_years=3.8)["score"], 33)

    def test_too_few_skills_has_no_score(self):
        job = sample_job(1)
        job["description"] = "Uses SQL." + " We are a friendly team." * 25
        self.assertIsNone(matching.match_job(job, {"SQL"}, my_years=3.8)["score"])

    def test_skills_in_the_title_count_as_must_haves(self):
        job = sample_job(0)
        job["title"] = "Oracle APEX Developer"
        self.assertLessEqual({"Oracle", "Oracle APEX"}, matching.job_skills(job)[0])

    def test_years_asked(self):
        self.assertEqual(matching.years_asked(sample_job(0)), 3.0)  # from the API's own field
        job = sample_job(1)
        job["description"] = "Requires 5+ years of experience with SQL. 2 years of Python."
        self.assertEqual(matching.years_asked(job), 5.0)  # only sentences that mention experience
        job["description"] = "3-5 years of relevant experience."
        self.assertEqual(matching.years_asked(job), 3.0)

    def test_level_check(self):
        self.assertEqual(matching.level_check("Senior Data Engineer"), "Reach")
        self.assertEqual(matching.level_check("Lead BI Developer"), "Reach")
        self.assertEqual(matching.level_check("Senior Data Analyst"), "Good fit")
        self.assertEqual(matching.level_check("Data Engineer II"), "Good fit")
        self.assertEqual(matching.level_check("Data Analyst Intern"), "Below your level")

    def test_years_of_experience(self):
        self.assertEqual(matching.my_years_of_experience(date(2026, 2, 1)), 3.0)


class ResumeFileTests(unittest.TestCase):

    def test_uses_newest_docx_and_skips_word_temp_files(self):
        with tempfile.TemporaryDirectory() as folder:
            write_resume(folder, "old.docx", "Excel")
            time.sleep(0.05)
            write_resume(folder, "new.docx", "Python and Snowflake")
            (Path(folder) / "~$new.docx").write_bytes(b"Word lock file")
            with mock.patch.object(matching, "APP_FOLDER", Path(folder)):
                resume = matching.find_resume_file()
            self.assertEqual(resume.name, "new.docx")
            self.assertEqual(matching.find_skills(matching.read_resume(resume)), {"Python", "Snowflake"})


class MasterFileTests(unittest.TestCase):

    def test_master_file_is_used_before_the_word_resume(self):
        with tempfile.TemporaryDirectory() as folder:
            write_resume(folder, "resume.docx", "Tableau")
            (Path(folder) / "master_resume.md").write_text(
                "## Skills\n- Strong: Python, SQL\n- Learning, never listed as a skill: Microsoft Fabric\n",
                encoding="utf-8")
            with mock.patch.object(matching, "APP_FOLDER", Path(folder)):
                skills, source = matching.load_my_skills()
        self.assertEqual((skills, source.name), ({"Python", "SQL"}, "master_resume.md"))


class AppTests(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.folder = Path(self.temp_dir.name)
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

    def run_search(self):
        with mock.patch("jobs_api.requests.get", return_value=fake_api_response()):
            app = open_app()
            click(app, "Search")
        self.assertFalse(app.exception)
        return app

    def test_scores_jobs_against_the_resume(self):
        write_resume(self.folder, "resume.docx", "Python, SQL, Snowflake and Airflow")
        app = self.run_search()

        table = app.dataframe[0].value
        self.assertEqual(table["Match"].iloc[0], 70)  # best match first
        self.assertTrue(table["Match"].isna().iloc[1])  # the posting with no skills listed goes last
        self.assertEqual(table["Level"].iloc[0], "Good fit")
        self.assertEqual(app.metric[0].value, "70%")  # details panel shows the top job
        page_text = " ".join(str(element.value) for element in app.markdown)
        self.assertIn("Missing must-haves:** ETL / data pipelines", page_text)

    def test_without_a_resume_it_still_works_and_says_what_to_do(self):
        app = self.run_search()
        self.assertEqual(len(app.dataframe[0].value), 2)
        self.assertTrue(any("Put your resume" in warning.value for warning in app.warning))

    def test_title_sets_fill_the_titles_box(self):
        with mock.patch("jobs_api.requests.get", return_value=fake_api_response()):
            app = open_app()
            app.selectbox[0].select("Mon/Wed/Fri: pipelines and BI").run()
        self.assertEqual(app.text_input[1].value, "ETL developer, BI engineer, SQL developer")


if __name__ == "__main__":
    unittest.main()
