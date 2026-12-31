"""
Offline tests for the online database. They need a throwaway Postgres on this computer:
set TEST_DATABASE_URL to it, or they're skipped. Its tables are erased before every test.

Run from the job-hunter folder:   python -m unittest discover tests
"""

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import streamlit as st

import cloud
import database
import jobs_api
import matching
import resume_docx
import test_step1
import test_step4
from app_helpers import click, open_app

TEST_URL = os.getenv("TEST_DATABASE_URL", "")
if TEST_URL and "@127.0.0.1" not in TEST_URL and "@localhost" not in TEST_URL:
    raise SystemExit("TEST_DATABASE_URL must be on this computer, because these tests erase it.")


class SafetyTests(unittest.TestCase):

    def test_tests_never_see_the_real_online_database(self):
        self.assertEqual(database.database_url(), "")

    def test_only_resumes_and_facts_are_written_to_disk(self):
        for name in ("app.py", ".env", "../evil.docx", "..\\evil.docx", "C:evil.docx"):
            self.assertIsNone(cloud.local_path(name), name)

    def test_an_unreachable_database_shows_a_message(self):
        url = "postgresql://nobody@127.0.0.1:1/none"
        with mock.patch.dict(os.environ, {"DATABASE_URL": url}), \
             mock.patch.object(database, "connect", side_effect=database.psycopg.OperationalError("down")):
            app = open_app()
        self.assertFalse(app.exception)
        self.assertIn("Couldn't reach the online database", app.error[0].value)


class OnPostgres:
    """Reruns another file's tests with Postgres in place of SQLite."""

    def setUp(self):
        patcher = mock.patch.dict(os.environ, {"DATABASE_URL": TEST_URL})
        patcher.start()
        self.addCleanup(patcher.stop)
        database.create_tables()
        with database.connect() as cursor:
            cursor.execute("TRUNCATE searches, jobs, applications, files, resume_requests")
        st.cache_data.clear()
        super().setUp()


@unittest.skipUnless(TEST_URL, "TEST_DATABASE_URL isn't set")
class SearchOnPostgres(OnPostgres, test_step1.AppTests):
    pass


@unittest.skipUnless(TEST_URL, "TEST_DATABASE_URL isn't set")
class ReviewOnPostgres(OnPostgres, test_step4.ReviewScreenTests):
    pass


@unittest.skipUnless(TEST_URL, "TEST_DATABASE_URL isn't set")
class CloudTests(OnPostgres, unittest.TestCase):

    def setUp(self):
        super().setUp()
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.pc, self.host = Path(temp.name, "pc"), Path(temp.name, "host")
        for folder in (self.pc, self.host):
            folder.mkdir()
        self.job = jobs_api.clean_job(test_step4.SAMPLE["data"]["jobs"][0])

    def on(self, folder):
        """Pretend to be your computer, or the online host with its own empty disk."""
        for patcher in (mock.patch.object(matching, "APP_FOLDER", folder),
                        mock.patch.object(resume_docx, "OUTPUT_FOLDER", folder / "tailored")):
            patcher.start()
            self.addCleanup(patcher.stop)
        return folder

    def test_resumes_reach_the_online_app(self):
        pc = self.on(self.pc)
        (pc / "tailored").mkdir()
        (pc / "master_resume.md").write_text(test_step4.MASTER_TEXT, encoding="utf-8")
        label = resume_docx.file_label(self.job)
        for number, name in enumerate((f"20260101_{label}.docx", f"20260101_{label}_2.docx")):
            document = test_step4.Document()
            document.add_paragraph(f"Version {number + 1}")
            document.save(pc / "tailored" / name)
            os.utime(pc / "tailored" / name, (1000 + number * 100,) * 2)
        self.assertEqual(len(cloud.files_to_send()), 3)
        cloud.send_files(cloud.files_to_send())
        self.assertEqual(cloud.files_to_send(), [])
        database.save_jobs([self.job])

        host = self.on(self.host)
        app = open_app("Cards", view="Ready to apply")
        self.assertFalse(app.exception)
        self.assertEqual((host / "master_resume.md").read_bytes(), (pc / "master_resume.md").read_bytes())
        self.assertEqual(resume_docx.resumes_for(self.job)[0].name, f"20260101_{label}_2.docx")  # newest first
        click(app, "Open")
        self.assertTrue(any("Version 2" in m.value for m in app.markdown))

    def test_survives_the_database_dropping_its_connections(self):
        database.save_jobs([self.job])
        with database.psycopg.connect(TEST_URL, autocommit=True) as admin:
            admin.execute("SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                          "WHERE datname = current_database() AND pid <> pg_backend_pid()")
        self.assertEqual(len(database.all_jobs()), 1)

    def test_jobs_db_is_copied_whole_and_only_once(self):
        with mock.patch.dict(os.environ, {"DATABASE_URL": ""}), \
             mock.patch.object(database, "DB_PATH", self.pc / "jobs.db"):
            database.create_tables()
            database.save_jobs([self.job])
            database.save_search("data engineer", "LA", {}, '{"note": "caf\u00e9 \u2014 100%?"}', 1)
            database.save_status(self.job["job_id"], "Applied", "sent.docx")
            before = cloud.local_rows()
        cloud.send_rows(before)
        for table, columns in cloud.COLUMNS.items():
            self.assertEqual(database.fetch(f"SELECT {columns} FROM {table}"), before[table])
        with self.assertRaises(ValueError):
            cloud.send_rows(before)
        self.assertEqual(len(database.all_jobs()), 1)


if __name__ == "__main__":
    unittest.main()
