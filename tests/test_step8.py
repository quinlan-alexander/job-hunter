"""
Offline tests for step 8 (the Tailor my resume button). A fake Claude Code stands in for the real one,
so nothing counts toward your plan.

Run from the job-hunter folder:   python -m unittest discover tests
"""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import database
import resume_docx
import resume_facts
import resume_requests
import tailor
import test_step4
import writer
from app_helpers import click, open_app
from test_step6 import TEST_URL, OnPostgres

SIGNED_IN = json.dumps({"loggedIn": True, "authMethod": "claude.ai"})


def reply(draft=None, **extra):
    return json.dumps({"is_error": False, "structured_output": draft and draft.model_dump(), **extra})


class PlanOnlyTests(unittest.TestCase):

    def test_claude_starts_without_api_keys_or_tools(self):
        done = subprocess.CompletedProcess([], 0, stdout=reply(test_step4.draft()))
        keys = {"ANTHROPIC_API_KEY": "x", "ANTHROPIC_AUTH_TOKEN": "x", "CLAUDE_CODE_USE_BEDROCK": "1"}
        with mock.patch.dict(os.environ, keys), mock.patch("subprocess.run", return_value=done) as run:
            writer.ask_plan("hello")
        self.assertFalse(set(keys) & set(run.call_args.kwargs["env"]))
        self.assertIn("PATH", {name.upper() for name in run.call_args.kwargs["env"]})
        command = run.call_args.args[0]
        self.assertEqual(command[command.index("--tools") + 1], "")
        self.assertEqual(run.call_args.kwargs["input"], "hello")  # not on the command line, where it could be cut off

    def test_limits_and_bad_answers_are_told_apart(self):
        for answer, error in ((reply(is_error=True, result="You've hit your limit"), writer.LimitReached),
                              (reply(is_error=True, api_error_status=429), writer.LimitReached),
                              (reply(is_error=True, result="Server error"), tailor.TailorError),
                              ("not json", tailor.TailorError), ("", tailor.TailorError)):
            with mock.patch.object(writer, "run_claude", return_value=answer), self.assertRaises(error):
                writer.ask_plan("hello")


class RequestTests(test_step4.WordFileTests):
    """The whole trip: ask in the app, write, review, approve."""

    def setUp(self):
        super().setUp()  # makes a Word resume to fill in
        master = self.folder / "master_resume.md"
        master.write_text(test_step4.MASTER_TEXT, encoding="utf-8")
        for patcher in (mock.patch.object(database, "DB_PATH", self.folder / "test.db"),
                        mock.patch.object(test_step4.matching, "APP_FOLDER", self.folder),
                        mock.patch.object(resume_facts, "MASTER_PATH", master),
                        mock.patch.object(resume_docx, "OUTPUT_FOLDER", self.folder / "tailored"),
                        mock.patch("matching.MIN_WORDS", 0)):
            patcher.start()
            self.addCleanup(patcher.stop)
        database.create_tables()
        self.jobs = [test_step4.jobs_api.clean_job(raw) for raw in test_step4.SAMPLE["data"]["jobs"]]
        database.save_jobs(self.jobs)
        self.job = self.jobs[0]
        self.id = self.job["job_id"]

    def write(self, *answers, signed_in=SIGNED_IN):
        with mock.patch.object(writer, "run_claude", side_effect=[signed_in, *answers]) as claude:
            writer.log.disabled = True
            writer.write_waiting()
        return claude

    def latest(self, job_id=None):
        return resume_requests.by_job()[job_id or self.id]["latest"]

    def open_app(self, layout="Table", view="All"):
        app = open_app(layout, view=view)
        self.assertFalse(app.exception)
        return app

    def text(self, app):
        return " ".join(item.value for kind in (app.markdown, app.caption, app.info, app.warning) for item in kind)

    def test_from_button_to_ready_resume(self):
        app = self.open_app()
        next(box for box in app.text_input if "focus on" in box.label).set_value("Focus on SQL").run()
        click(app, "Tailor my resume")
        self.assertFalse(app.exception)
        self.assertIn("Waiting for your computer", self.text(app))
        self.assertNotIn("Tailor my resume", [button.label for button in app.button])

        claude = self.write(reply(test_step4.draft()))
        self.assertIn("Focus on SQL", claude.call_args.kwargs["text"])
        self.assertNotIn("test@example.com", claude.call_args.kwargs["text"])
        self.assertEqual(self.latest()["status"], "Draft")
        self.assertEqual(resume_docx.resumes_for(self.job), [])  # not a resume until it's approved

        app = self.open_app()
        page = self.text(app)
        self.assertIn("Draft to review", page)
        self.assertRegex(page, r"Meets \d+ of \d+ requirements")
        self.assertIn("Was: Built a SQL Server hub", page)
        click(app, "Approve")
        self.assertFalse(app.exception)
        ready = resume_docx.resumes_for(self.job)
        self.assertEqual(len(ready), 1)
        self.assertIn("Built a hub loading 10 Snowflake tables", test_step4.matching.read_resume(ready[0]))
        self.assertEqual(dict(zip(app.dataframe[0].value["Title"], app.dataframe[0].value["Status"]))["Data Engineer"],
                         "Resume ready")

    def test_drafts_have_their_own_view(self):
        other = self.jobs[1]["job_id"]
        resume_requests.add(other)
        self.write(reply(test_step4.draft()))
        app = self.open_app("Cards", "Drafts")
        self.assertIn("Draft ready", self.text(app))
        click(app, "Open")
        self.assertIn("Draft to review", self.text(app))
        click(app, "Discard")
        self.assertEqual(self.latest(other)["status"], "Discarded")
        self.assertIn("No drafts to review", self.text(self.open_app("Cards", "Drafts")))

    def test_a_failed_approve_says_so_and_can_be_retried(self):
        resume_requests.add(self.id)
        self.write(reply(test_step4.draft()))
        app = self.open_app("Cards", "Drafts")
        click(app, "Open")
        # What happened online: the server was still running an older resume_docx.py after an update
        with mock.patch.object(resume_docx, "new_path", side_effect=AttributeError("new_path")), \
                self.assertLogs(level="ERROR"):
            click(app, "Approve")
        self.assertIn("didn't work", " ".join(error.value for error in app.error))
        self.assertEqual(self.latest()["status"], "Draft")
        click(app, "Approve")
        self.assertFalse(app.error)
        self.assertEqual(self.latest()["status"], "Approved")

    def test_after_approving_the_job_stays_open_with_the_new_resume_picked(self):
        older = resume_docx.new_path(self.job)
        older.parent.mkdir(exist_ok=True)
        older.write_bytes(next(self.folder.glob("*.docx")).read_bytes())
        os.utime(older, (1, 1))
        resume_requests.add(self.id)
        self.write(reply(test_step4.draft()))
        app = self.open_app("Cards", "Drafts")
        click(app, "Open")
        click(app, "Approve")
        newest = resume_docx.resumes_for(self.job)[0].name
        self.assertNotEqual(newest, older.name)
        self.assertIn("Next: download it", " ".join(message.value for message in app.success))
        self.assertEqual(next(box for box in app.selectbox if box.label == "Resume for this job").value, newest)
        self.assertNotIn("Approve", [button.label for button in app.button])
        click(app, "Mark as applied")
        self.assertEqual(database.applications()[self.id]["resume_file"], newest)

    def test_approving_in_the_table_stays_on_that_job(self):
        for job in self.jobs[:2]:
            resume_requests.add(job["job_id"])
            self.write(reply(test_step4.draft()))
        app = self.open_app(view="Drafts")
        opened = app.subheader[-1].value
        click(app, "Approve")
        self.assertEqual(app.subheader[-1].value, opened)
        self.assertNotIn("Approve", [button.label for button in app.button])  # not the other job's draft
        self.assertEqual(next(w for w in app.segmented_control if w.label == "Show").value, "Ready to apply")
        self.assertEqual(list(app.dataframe[0].value["Status"]), ["Resume ready"])

    def test_false_claims_never_become_a_draft(self):
        bad = reply(test_step4.draft(bullets=[(1, "Loaded 950,000 records"), (4, "Handled ETL")]))
        resume_requests.add(self.id)
        claude = self.write(bad, bad)
        self.assertEqual(claude.call_count, 3)  # sign-in check, one try, one retry
        self.assertEqual(self.latest()["status"], "Failed")
        self.assertIn("950000", self.latest()["problem"])
        self.assertIsNone(self.latest()["draft"])
        self.assertIn("wasn't written", self.text(self.open_app()))

    def test_a_double_tap_asks_once(self):
        resume_requests.add(self.id)
        resume_requests.add(self.id)
        self.assertEqual(database.fetch("SELECT COUNT(*) FROM resume_requests")[0][0], 1)

    def test_a_new_draft_builds_on_the_last_and_approving_closes_the_other(self):
        resume_requests.add(self.id)
        self.write(reply(test_step4.draft()))
        resume_requests.add(self.id, "Shorter")
        claude = self.write(reply(test_step4.draft(bullets=[(1, "Built a hub"), (4, "Handled ETL")])))
        self.assertIn("<previous_version>", claude.call_args.kwargs["text"])
        drafts = resume_requests.by_job()[self.id]["drafts"]
        self.assertEqual(len(drafts), 2)  # the earlier version is still there
        self.assertIsNotNone(resume_requests.approve(drafts[1]["request_id"], self.job))
        self.assertIsNone(resume_requests.approve(drafts[1]["request_id"], self.job))  # a second tap does nothing
        self.assertEqual(resume_requests.by_job()[self.id]["drafts"], [])
        self.assertEqual(len(resume_docx.resumes_for(self.job)), 1)

    def test_reaching_the_limit_waits_and_stops(self):
        for job in self.jobs:
            resume_requests.add(job["job_id"])
        claude = self.write(reply(is_error=True, result="You've hit your session limit"))
        self.assertEqual(claude.call_count, 2)
        self.assertEqual([self.latest(job["job_id"])["status"] for job in self.jobs], ["Waiting", "Waiting"])
        self.assertIn("limit was reached", self.text(self.open_app()))

    def test_stops_when_not_signed_in_with_the_plan(self):
        resume_requests.add(self.id)
        claude = self.write(signed_in=json.dumps({"loggedIn": True, "authMethod": "console"}))
        self.assertEqual(claude.call_count, 1)  # nothing was asked
        self.assertEqual(self.latest()["status"], "Failed")

    def test_writes_three_at_most_and_oldest_first(self):
        jobs = [{**self.job, "job_id": f"job-{i}"} for i in range(4)]
        database.save_jobs(jobs)
        for job in jobs:
            resume_requests.add(job["job_id"])
        self.write(*[reply(test_step4.draft())] * 4)
        self.assertEqual([self.latest(job["job_id"])["status"] for job in jobs], ["Draft"] * 3 + ["Waiting"])

    def test_interrupted_requests_are_picked_up_again(self):
        resume_requests.add(self.id)
        self.assertIsNotNone(resume_requests.claim_next())
        self.assertIsNone(resume_requests.claim_next())  # a second writer can't take it too
        resume_requests.restart_stuck()
        self.assertEqual(self.latest()["status"], "Writing")  # still fresh
        database.write("UPDATE resume_requests SET updated_at = ?", [("2026-01-01T00:00:00+00:00",)])
        resume_requests.restart_stuck()
        self.assertEqual(self.latest()["status"], "Waiting")

    def test_checklist_puts_must_haves_first(self):
        items = resume_requests.checklist(self.job, "Python", 1)
        self.assertIn(("Python", True, True), items)
        self.assertTrue(any(not met for _, met, _ in items))
        musts = [is_must for _, _, is_must in items]
        self.assertEqual(musts, sorted(musts, reverse=True))


@unittest.skipUnless(TEST_URL, "TEST_DATABASE_URL isn't set")
class RequestsOnPostgres(OnPostgres, RequestTests):

    def test_an_approved_resume_is_stored_online(self):
        resume_requests.add(self.id)
        self.write(reply(test_step4.draft()))
        name = resume_requests.approve(self.latest()["request_id"], self.job)
        saved = database.fetch("SELECT content FROM files WHERE name = ?", (name,))[0][0]
        self.assertEqual(bytes(saved), (self.folder / "tailored" / name).read_bytes())


if __name__ == "__main__":
    unittest.main()
