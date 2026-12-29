"""
Offline tests for step 5 (jobs on employers' own sites). Nothing is downloaded.

Run from the job-hunter folder:   python -m unittest discover tests
"""

import gzip
import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import requests
import streamlit as st

import database
import employer_jobs
import matching
from app_helpers import click, open_app

NOW = datetime(2026, 12, 28, tzinfo=timezone.utc)
LA, PASADENA, SF = [34.05, -118.24], [34.15, -118.14], [37.77, -122.42]


def entry(title="Data Engineer", company="acme", location="Los Angeles, CA", coords=LA, days_old=1, ats="Greenhouse",
          url="https://job-boards.greenhouse.io/acme/jobs/1", remote=False, now=NOW):
    return {"title": title, "company": company, "location": location, "coords": coords, "url": url, "ats": ats,
            "remote": remote, "first_seen": (now - timedelta(days=days_old)).isoformat()}


def index(*jobs):
    return {"fetched_at": NOW.isoformat(), "jobs": list(jobs),
            "places": {"los angeles, ca": LA, "pasadena, ca": PASADENA, "san francisco, ca": SF}}


def response(body=None, text="", content=b"", ok=True):
    fake = mock.Mock(ok=ok, text=text, content=content)
    fake.json.return_value = body
    return fake


class IndexTests(unittest.TestCase):

    def test_picks_data_jobs_by_title(self):
        for title in ("Data Engineer", "BI Developer", "SQL Reporting Analyst", "Analytics Engineer II"):
            self.assertTrue(employer_jobs.is_data_job(title), title)
        for title in ("Data Center Engineer", "Mechanical Engineer", "Data Entry Analyst", "Database Sales Rep"):
            self.assertFalse(employer_jobs.is_data_job(title), title)

    def test_only_known_job_sites_are_contacted(self):
        self.assertTrue(employer_jobs.on_a_job_site("https://jobs.lever.co/acme/1"))
        self.assertFalse(employer_jobs.on_a_job_site("https://evil-lever.co/acme/1"))
        self.assertFalse(employer_jobs.on_a_job_site("https://example.com/lever.co"))
        self.assertFalse(employer_jobs.on_a_job_site("http://jobs.lever.co/acme/1"))

    def test_downloads_once_then_reuses_it_and_survives_an_outage(self):
        chunk = gzip.compress(json.dumps([entry(), entry(title="Chef", url="https://jobs.lever.co/a/2")]).encode())
        answers = [response({"chunks": ["one.gz"]}), response(content=chunk)]
        with tempfile.TemporaryDirectory() as folder, \
             mock.patch.object(employer_jobs, "INDEX_PATH", Path(folder) / "index.json"), \
             mock.patch("employer_jobs.requests.get", side_effect=answers) as get:
            self.assertEqual(len(employer_jobs.load_index()["jobs"]), 1)  # the chef job is left out
            employer_jobs.load_index()
            self.assertEqual(get.call_count, 2)

            get.side_effect = requests.ConnectionError()
            with mock.patch.object(employer_jobs, "REUSE_INDEX_FOR_HOURS", 0):
                self.assertEqual(len(employer_jobs.load_index()["jobs"]), 1)  # the old copy still works
                employer_jobs.INDEX_PATH.unlink()
                with self.assertRaises(employer_jobs.EmployerSearchError):
                    employer_jobs.load_index()


class NearbyTests(unittest.TestCase):

    def titles(self, *jobs, **options):
        settings = {"location": "Los Angeles, CA", "radius_miles": 25, "date_posted": "week", "now": NOW, **options}
        return [job["title"] for job in employer_jobs.nearby_jobs(index(*jobs), **settings)]

    def test_radius_age_and_remote(self):
        jobs = [entry("Near", coords=PASADENA, url="1"), entry("Far", coords=SF, url="2"),
                entry("Old", days_old=20, url="3"), entry("Remote", remote=True, days_old=2, url="4")]
        self.assertEqual(self.titles(*jobs), ["Near", "Remote"])  # newest first
        self.assertEqual(self.titles(*jobs, date_posted="month"), ["Near", "Remote", "Old"])
        self.assertEqual(self.titles(*jobs, remote_only=True), ["Remote"])

    def test_jobs_open_in_several_cities(self):
        self.assertEqual(self.titles(entry("Yes", location="San Francisco, CA; Pasadena, CA", coords=None)), ["Yes"])
        self.assertEqual(self.titles(entry("No", location="San Francisco, CA; Austin, TX", coords=None)), [])

    def test_unknown_place_gives_a_clear_message(self):
        with self.assertRaisesRegex(employer_jobs.EmployerSearchError, "City, ST"):
            self.titles(entry(), location="Nowhereville")


class PostingTests(unittest.TestCase):

    def test_html_becomes_readable_text(self):
        self.assertEqual(employer_jobs.to_text("&lt;p&gt;Uses SQL &amp;amp; Python&lt;/p&gt;&lt;ul&gt;&lt;li&gt;dbt&lt;/li&gt;"
                                               "&lt;/ul&gt;"), "Uses SQL & Python\n• dbt")

    def test_reads_a_posting_and_scores_like_any_other_job(self):
        body = {"company_name": "Acme Inc", "content": "Python, SQL and dbt. " * 40}
        with mock.patch("employer_jobs.requests.get", return_value=response(body)):
            job = employer_jobs.to_job(entry())
        self.assertEqual((job["company"], job["publisher"]), ("Acme Inc", "Employer site"))
        self.assertEqual(matching.match_job(job, {"Python", "SQL"}, 3.9)["score"], 67)

    def test_reads_the_search_engine_summary_on_other_sites(self):
        page = ('<script type="application/ld+json">{"@type": "JobPosting", "description": "<p>Uses SQL</p>", '
                '"hiringOrganization": {"name": "Acme"}}</script>')
        with mock.patch("employer_jobs.allowed_by_robots", return_value=True), \
             mock.patch("employer_jobs.requests.get", return_value=response(text=page)):
            self.assertEqual(employer_jobs.read_job_page("https://acme.bamboohr.com/careers/1"), ("Acme", "Uses SQL"))

    def test_pages_blocked_by_robots_txt_are_not_read(self):
        rules = response(text="User-agent: *\nDisallow: /")
        with mock.patch("employer_jobs.requests.get", return_value=rules) as get:
            self.assertEqual(employer_jobs.read_job_page("https://acme.bamboohr.com/careers/1"), (None, ""))
            self.assertEqual(get.call_count, 1)  # only robots.txt itself

    def test_reads_workable_and_bamboohr(self):
        page = mock.Mock(ok=True, url="https://apply.workable.com/acme/j/ABC")
        board = response({"name": "Acme", "jobs": [{"shortcode": "ABC", "description": "<p>Uses SQL</p>"}]})
        with mock.patch("employer_jobs.requests.get", side_effect=[page, board]):
            job = employer_jobs.to_job(entry(ats="Workable", url="https://apply.workable.com/j/ABC"))
        self.assertEqual((job["company"], job["description"]), ("Acme", "Uses SQL"))

        detail = response({"result": {"jobOpening": {"description": "<p>Uses SQL</p>"}}})
        with mock.patch("employer_jobs.requests.get", return_value=detail) as get:
            job = employer_jobs.to_job(entry(ats="BambooHR", url="https://acme.bamboohr.com/careers/7"))
        self.assertEqual(job["description"], "Uses SQL")
        self.assertEqual(get.call_args.args[0], "https://acme.bamboohr.com/careers/7/detail")

    def test_closed_postings_are_dropped(self):
        with mock.patch("employer_jobs.requests.get", return_value=mock.MagicMock(ok=False)):
            self.assertIsNone(employer_jobs.to_job(entry()))

    def test_employer_posting_replaces_the_copy(self):
        direct = [{"company": "Anduril Industries", "title": "Data Engineer"}]
        copies = [{"company": "Anduril", "title": "Data  engineer"}, {"company": "Anduril", "title": "BI Analyst"},
                  {"company": "Other", "title": "Data Engineer"}]
        self.assertEqual(employer_jobs.drop_copies(copies, direct), copies[1:])


class AppTests(unittest.TestCase):

    def test_app_shows_employer_jobs_and_hides_teasers(self):
        sample = (Path(__file__).parent / "sample_response.json").read_text()
        body = {"company_name": "Acme Inc", "content": "Python, SQL and dbt. " * 40}
        with mock.patch("employer_jobs.requests.get", return_value=response(body)):
            direct = employer_jobs.to_job(entry(now=datetime.now(timezone.utc)))
        api = mock.Mock(status_code=200, text=sample)
        api.json.return_value = json.loads(sample)
        st.cache_data.clear()
        with tempfile.TemporaryDirectory() as folder, \
             mock.patch.object(database, "DB_PATH", Path(folder) / "test.db"), \
             mock.patch.object(matching, "APP_FOLDER", Path(folder)), \
             mock.patch.dict(os.environ, {"JSEARCH_API_KEY": "test-key"}), \
             mock.patch("jobs_api.requests.get", return_value=api), \
             mock.patch("employer_jobs.search", return_value=([direct], 2)):
            app = open_app()
            click(app, "Search")
            self.assertFalse(app.exception)
            self.assertEqual(set(app.dataframe[0].value["Found on"]), {"LinkedIn", "Employer site"})
            self.assertTrue(any("1 hidden with almost no description" in c.value for c in app.caption))
            self.assertIn(direct["job_id"], [job["job_id"] for job in database.all_jobs()])

            box = next(box for box in app.checkbox if box.label.startswith("Hide listings"))
            box.uncheck().run()
            self.assertEqual(len(app.dataframe[0].value), 3)
        st.cache_data.clear()


if __name__ == "__main__":
    unittest.main()
