"""
Offline tests for step 4 (tailored resumes). A fake client stands in for Claude, so nothing is billed.

Run from the job-hunter folder:   python -m unittest discover tests
"""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from docx import Document

import database
import jobs_api
import matching
import resume_docx
import resume_facts
import resume_requests
import tailor
from app_helpers import click, open_app

SAMPLE = json.loads((Path(__file__).parent / "sample_response.json").read_text())

MASTER_TEXT = """# Facts
## Summary
- Data analyst with nearly 4 years of experience building data pipelines for a school district

## LAUSD, Data Analyst, Feb. 2023 - Present
### Hub
Facts
- Uses Python and Snowflake, loading 10 tables
Approved bullets
- Built a SQL Server hub that loads 10 Snowflake tables covering
  850,000+ records
- Cut run time from an hour to 5 minutes
Don't claim
- That it serves 99 schools
### Dashboard
Approved bullets
- Built a Power BI dashboard shared by the director

## Estes practicum
Approved bullets
- Handled ETL for 2 million rows with pandas

## Skills
- Strong: Python (pandas, SQLAlchemy), SQL (T-SQL), Snowflake, Power BI (DAX)
- Learning, never listed as a skill: Microsoft Fabric
"""


def load_master():
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "master.md"
        path.write_text(MASTER_TEXT, encoding="utf-8")
        return resume_facts.load(path)


def draft(summary="Data analyst with nearly 4 years of experience building data pipelines",
          skills=("Snowflake",), bullets=((1, "Built a hub loading 10 Snowflake tables"),
                                          (4, "Handled ETL for 2 million rows"))):
    return tailor.TailoredResume(summary=summary, skills=list(skills),
                                 bullets=[{"id": i, "text": t} for i, t in bullets])


def fake_client(*drafts):
    client = mock.Mock()
    client.messages.parse.side_effect = [
        mock.Mock(stop_reason="end_turn", parsed_output=d, usage=mock.Mock(input_tokens=1000, output_tokens=2000))
        for d in drafts]
    return client


class MasterFileTests(unittest.TestCase):

    def test_reads_bullets_skills_and_wrapped_lines(self):
        master = load_master()
        self.assertEqual([b["job"] for b in master["bullets"]], ["LAUSD", "LAUSD", "LAUSD", "Estes"])
        self.assertTrue(master["bullets"][0]["text"].endswith("covering 850,000+ records"))
        self.assertEqual(master["skills"][0], "Python (pandas, SQLAlchemy)")
        self.assertEqual(len(master["skills"]), 4)

    def test_dont_claim_lines_are_not_facts(self):
        self.assertNotIn("99", load_master()["bullets"][0]["facts"])


class FactCheckTests(unittest.TestCase):

    def problems_with(self, text, bullet_id=1):
        other = (4, "Handled ETL for 2 million rows")
        bullets = [(bullet_id, text)] if bullet_id == 4 else [(bullet_id, text), other]
        if bullet_id == 4:
            bullets.append((1, "Built a hub loading 10 Snowflake tables"))
        return " | ".join(tailor.check_draft(draft(bullets=bullets), load_master()))

    def test_true_rewording_passes(self):
        self.assertEqual(self.problems_with("Built data quality checks and data pipelines from Snowflake for "
                                            "850,000+ records across ten tables"), "")

    def test_changed_numbers_and_units_are_caught(self):
        self.assertIn("950000", self.problems_with("Loaded 950,000+ records"))
        self.assertIn("5 million", self.problems_with("Loaded 5 million records"))
        self.assertIn("99", self.problems_with("Served 99 schools"))

    def test_tools_from_elsewhere_are_caught(self):
        self.assertIn("Kafka", self.problems_with("Built Kafka streams"))
        self.assertIn("Power BI", self.problems_with("Built a hub feeding Power BI"))  # true, but another project
        self.assertIn("Informatica", self.problems_with("Built a hub with Informatica"))  # not in skills.py

    def test_inflated_titles_and_phrases_are_caught(self):
        self.assertIn("engineer", self.problems_with("Worked as data engineer on a hub"))
        self.assertIn("fully automated", self.problems_with("Built a fully automated hub"))
        self.assertIn("'engineer'", " ".join(tailor.check_draft(
            draft(summary="Data engineer with nearly 4 years of experience"), load_master())))

    def test_blocked_phrase_is_allowed_only_where_the_facts_say_it(self):
        text = "Built a fully automated process"
        self.assertEqual(tailor.check_text(text, "The process is fully automated", text), [])
        self.assertIn("the phrase 'fully automated'", tailor.check_text(text, "The process", text))

    def test_skills_ids_and_counts_are_checked(self):
        master = load_master()
        self.assertIn("Microsoft Fabric", " ".join(tailor.check_draft(draft(skills=["Microsoft Fabric"]), master)))
        self.assertIn("no approved bullet", " ".join(tailor.check_draft(draft(bullets=[(42, "Built it")]), master)))
        self.assertIn("Estes: needs", " ".join(tailor.check_draft(draft(bullets=[(1, "Built a hub")]), master)))
        self.assertIn("used twice", " ".join(tailor.check_draft(
            draft(bullets=[(1, "Built a hub"), (1, "Built a hub"), (4, "Handled ETL")]), master)))


class TailorTests(unittest.TestCase):

    job = jobs_api.clean_job(SAMPLE["data"]["jobs"][0])

    def test_good_draft_uses_one_request(self):
        client = fake_client(draft())
        result = tailor.tailor_resume(self.job, load_master(), client=client)
        self.assertEqual(result["problems"], [])
        self.assertEqual(client.messages.parse.call_count, 1)
        self.assertEqual(result["skills"][0], "Snowflake")
        self.assertEqual(len(result["skills"]), 4)  # skills Claude left out are added back
        self.assertAlmostEqual(result["cost"], 0.022)

    def test_bad_draft_is_retried_once_with_the_reasons(self):
        bad = draft(bullets=[(1, "Loaded 950,000 records"), (4, "Handled ETL")])
        client = fake_client(bad, draft())
        self.assertEqual(tailor.tailor_resume(self.job, load_master(), client=client)["problems"], [])
        self.assertIn("950000", client.messages.parse.call_args.kwargs["messages"][0]["content"])

        client = fake_client(bad, bad)
        self.assertTrue(tailor.tailor_resume(self.job, load_master(), client=client)["problems"])
        self.assertEqual(client.messages.parse.call_count, 2)

    def test_unfinished_answer_gives_a_clear_message(self):
        client = mock.Mock()
        client.messages.parse.return_value = mock.Mock(stop_reason="max_tokens", parsed_output=None)
        with self.assertRaisesRegex(tailor.TailorError, "didn't finish"):
            tailor.tailor_resume(self.job, load_master(), client=client)


class WordFileTests(unittest.TestCase):

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        document = Document()
        for text in ("Test Person", "test@example.com", "Old summary", "SKILLS"):
            document.add_paragraph(text)
        for label in ("Languages: ", "Data & BI: "):
            paragraph = document.add_paragraph()
            paragraph.add_run(label).bold = True
            paragraph.add_run("old")
        for text, bullets in (("Los Angeles Unified School District\tFeb. 2023", 2), ("Estes Express Lines", 1)):
            document.add_paragraph(text)
            document.add_paragraph("Data Analyst")
            for _ in range(bullets):
                paragraph = document.add_paragraph()
                paragraph._p.get_or_add_pPr().get_or_add_numPr()
                paragraph.add_run("Old bullet").italic = True
        document.add_paragraph("EDUCATION")
        document.save(self.folder / "resume.docx")
        patcher = mock.patch("matching.find_resume_file", return_value=self.folder / "resume.docx")
        patcher.start()
        self.addCleanup(patcher.stop)

    def save(self, *bullets, problems=()):
        result = {"summary": "New summary", "skills": ["SQL (T-SQL)", "Snowflake"], "problems": list(problems),
                  "bullets": [{"id": i, "text": t} for i, t in bullets]}
        return resume_docx.save_resume(result, load_master(), {"company": "A/B Co.", "title": "Data Engineer"},
                                       folder=self.folder / "tailored")

    def test_changes_only_the_allowed_parts(self):
        path = self.save((1, "One"), (4, "Estes one"), (2, "Two"), (3, "Three"))  # one more than the original
        paragraphs = Document(path).paragraphs
        self.assertEqual([p.text for p in paragraphs], [
            "Test Person", "test@example.com", "New summary", "SKILLS", "Languages: SQL (T-SQL)",
            "Data & BI: Snowflake", "Los Angeles Unified School District\tFeb. 2023", "Data Analyst",
            "One", "Two", "Three", "Estes Express Lines", "Data Analyst", "Estes one", "EDUCATION"])
        self.assertTrue(all(p.runs[0].italic for p in paragraphs if p.text in ("One", "Two", "Three", "Estes one")))

    def test_removes_unused_bullets_and_never_overwrites(self):
        first = self.save((1, "One"), (4, "Estes one"))
        self.assertNotIn("Old bullet", [p.text for p in Document(first).paragraphs])
        self.assertNotEqual(first, self.save((1, "One"), (4, "Estes one")))

    def test_finds_the_resumes_for_a_job(self):
        first, second = self.save((1, "One"), (4, "Two")), self.save((1, "One"), (4, "Two"))
        job = {"company": "A/B Co.", "title": "Data Engineer"}
        self.assertEqual({p.name for p in resume_docx.resumes_for(job, first.parent)}, {first.name, second.name})
        self.assertEqual(resume_docx.resumes_for({**job, "title": "Data"}, first.parent), [])

    def test_downloads_are_named_for_the_employer(self):
        path = Path(tempfile.mkdtemp()) / "20260101_x_2.docx"
        self.addCleanup(lambda: (path.unlink(), path.parent.rmdir()))
        document = Document()
        document.add_paragraph("")
        document.add_paragraph("Zoë Sample")
        document.save(path)
        for company, expected in (("Puffco", "Puffco"), ("Snap Inc.", "Snap"), ("Spotter, Inc", "Spotter"),
                                  ("West Advanced Technologies (WATI)", "West_Advanced_Technologies"),
                                  ("Mercury Insurance Services, LLC", "Mercury_Insurance_Services"),
                                  ("Re:Build Manufacturing", "Re_Build_Manufacturing"), ("LTM", "LTM")):
            self.assertEqual(resume_docx.download_name(path, {"company": company}), f"Zoe_Sample_Resume_{expected}.docx")

    def test_rejected_drafts_cannot_be_saved(self):
        with self.assertRaises(ValueError):
            self.save((1, "One"), problems=["Bullet 1: wrong"])


class ReviewScreenTests(unittest.TestCase):

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        folder = Path(temp.name)
        document = Document()
        document.add_paragraph("Tailored summary")
        self.resume = "20260101_Example_Data_Co_Data_Engineer.docx"
        document.save(folder / self.resume)
        for patcher in (mock.patch.object(database, "DB_PATH", folder / "test.db"),
                        mock.patch.object(matching, "APP_FOLDER", folder),
                        mock.patch.object(resume_docx, "OUTPUT_FOLDER", folder),
                        mock.patch("matching.MIN_WORDS", 0)):
            patcher.start()
            self.addCleanup(patcher.stop)
        database.create_tables()
        self.jobs = [jobs_api.clean_job(raw) for raw in SAMPLE["data"]["jobs"]]
        database.save_jobs(self.jobs)

    def open_app(self, layout="Table", view="All"):
        app = open_app(layout, view=view)
        self.assertFalse(app.exception)
        return app

    def show(self, app, view):
        next(w for w in app.segmented_control if w.label == "Show").set_value(view).run()
        self.assertFalse(app.exception)

    def test_a_job_goes_from_tailored_to_applied(self):
        self.assertEqual(list(self.open_app(view="To review").dataframe[0].value["Title"]), ["Analytics Engineer"])
        app = self.open_app()  # shows saved jobs without searching
        table = app.dataframe[0].value
        self.assertEqual(dict(zip(table["Title"], table["Status"])),
                         {"Data Engineer": "Resume ready", "Analytics Engineer": "New"})
        self.assertTrue(any("Tailored summary" in m.value for m in app.markdown))

        self.show(app, "Ready to apply")
        click(app, "Mark as applied")
        record = database.applications()["test-job-1"]
        self.assertEqual((record["status"], record["resume_file"]), ("Applied", self.resume))
        self.assertIsNotNone(record["applied_at"])
        self.assertTrue(any("Nothing ready yet" in i.value for i in app.info))  # done, so out of the way

        self.show(app, "Applied")
        self.assertEqual(list(app.dataframe[0].value["Title"]), ["Data Engineer"])
        self.assertTrue(any("Applied" in c.value and self.resume in c.value for c in app.caption))

        click(app, "Move back to review")
        self.assertEqual(database.applications()["test-job-1"]["status"], "Tailored")
        database.save_status("test-job-1", "Applied", self.resume)

        # It's remembered the next time the app opens
        self.assertEqual(list(self.open_app(view="Applied").dataframe[0].value["Title"]), ["Data Engineer"])

    def test_cards_open_skip_and_apply(self):
        app = self.open_app("Cards", "Ready to apply")
        self.assertEqual(len(app.dataframe), 0)
        page = " ".join(m.value for m in app.markdown)
        self.assertIn("Resume ready", page)
        self.assertNotIn("Your resume", page)  # details stay closed until you open a card

        click(app, "Open")  # best match first
        self.assertFalse(app.exception)
        self.assertTrue(any("Your resume" in m.value for m in app.markdown))
        click(app, "Mark as applied")
        self.assertEqual(database.applications()["test-job-1"]["resume_file"], self.resume)

        self.show(app, "To review")
        click(app, "Skip")  # the only card there
        self.assertEqual(database.applications()["test-job-2"]["status"], "Skipped")
        self.assertTrue(any("No jobs under To review" in i.value for i in app.info))

    def test_long_shots_are_hidden_until_asked_for(self):
        database.save_jobs([{**self.jobs[0], "job_id": "senior", "title": "Senior Data Engineer"}])
        self.assertEqual(len(self.open_app().dataframe[0].value), 3)
        app = open_app(long_shots=False, view="All")
        self.assertEqual(set(app.dataframe[0].value["Title"]), {"Data Engineer", "Analytics Engineer"})
        self.assertTrue(any("1 long shots hidden" in c.value for c in app.caption))

    def test_cards_show_ten_at_a_time(self):
        database.save_jobs([{**self.jobs[0], "job_id": f"job-{i}", "title": f"Data Engineer {i}"} for i in range(12)])
        app = self.open_app("Cards")
        opens = lambda: sum(button.label == "Open" for button in app.button)
        self.assertEqual(opens(), 10)
        click(app, "Show more (4 left)")
        self.assertEqual(opens(), 14)

    def test_each_sort_does_what_it_says(self):
        """Drafts used to be pinned to the top, so "Best match" started with a 43% match."""
        def job(number, posted):
            return {**self.jobs[0], "job_id": f"job-{number}", "title": f"Job {number}", "posted_utc": posted}
        database.save_jobs([job(1, "2026-12-01T00:00:00.000Z"), job(2, "2026-12-03T00:00:00.000Z"),
                            job(3, "2026-12-02T00:00:00.000Z")])
        resume_requests.add("job-1")
        resume_requests.finish(resume_requests.claim_next()["request_id"], "Draft",
                               {"summary": "S", "was_summary": "S", "bullets": [], "skills": []}, b"x")
        scores = {"Job 1": 33, "Job 2": 60, "Job 3": 90}

        def fake_match(job, *_):
            return {"score": scores.get(job["title"]), "level": "Good fit", "years_asked": None, "years_ok": True,
                    "have": [], "missing_must": [], "missing_nice": []}
        with mock.patch("matching.match_job", fake_match), \
                mock.patch("matching.load_my_skills", return_value=({"SQL"}, Path("resume.docx"))):
            app = self.open_app()
            self.assertEqual(list(app.dataframe[0].value["Title"])[:3], ["Job 3", "Job 2", "Job 1"])
            next(r for r in app.radio if r.label == "Sort by").set_value("Newest").run()
            self.assertEqual(list(app.dataframe[0].value["Title"])[:3], ["Job 2", "Job 3", "Job 1"])
            self.show(app, "Skipped")  # an empty view mustn't reset the sort
            self.show(app, "All")
            self.assertEqual(next(r for r in app.radio if r.label == "Sort by").value, "Newest")

    def test_a_search_keeps_jobs_you_are_working_on(self):
        app = open_app(view="Ready to apply")
        app.session_state["jobs"] = [self.jobs[1]]  # a search that didn't find the job with a resume
        app.run()
        self.assertEqual(list(app.dataframe[0].value["Title"]), ["Data Engineer"])
        self.show(app, "To review")
        self.assertEqual(list(app.dataframe[0].value["Title"]), ["Analytics Engineer"])

    def test_the_table_never_swaps_in_another_job(self):
        """The next job used to fill the same spot, so a second click marked the wrong one."""
        app = self.open_app(view="Ready to apply")
        database.save_status("test-job-2", "Tailored")
        with mock.patch.object(resume_docx, "resumes_for", return_value=[resume_docx.OUTPUT_FOLDER / self.resume]):
            app.run()
            self.assertEqual(len(app.dataframe[0].value), 2)
            click(app, "Mark as applied")
            self.assertEqual(len(app.dataframe[0].value), 1)
            self.assertNotIn("Mark as applied", [button.label for button in app.button])
        self.assertIn("now under Applied", app.toast[0].value)

    def test_finished_jobs_dont_offer_a_new_draft(self):
        database.save_status("test-job-1", "Applied", self.resume)
        app = self.open_app(view="Applied")
        self.assertNotIn("Tailor my resume", [button.label for button in app.button])
        click(app, "Move back to review")
        self.assertIn("now under Ready to apply", app.toast[0].value)

    def test_changing_the_cert_keeps_the_sort(self):
        app = self.open_app()
        sort = lambda: next(r for r in app.radio if r.label == "Sort by")
        cert = lambda: next(s for s in app.selectbox if "cert" in s.label)
        with mock.patch("matching.load_my_skills", return_value=({"SQL"}, Path("resume.docx"))):
            app.run()
            sort().set_value("Newest").run()
            cert().set_value(cert().options[1]).run()
            self.assertEqual(sort().value, "Newest")
            sort().set_value("Biggest cert gain").run()
            cert().set_value("None").run()
            self.assertEqual(sort().value, "Best match")
            self.assertFalse(app.exception)

    def test_an_empty_search_still_shows_ready_jobs(self):
        app = open_app(view="Ready to apply")
        app.session_state["jobs"] = []
        app.run()
        self.assertTrue(any("No jobs found" in w.value for w in app.warning))
        self.assertEqual(list(app.dataframe[0].value["Title"]), ["Data Engineer"])

    def test_an_empty_review_list_mentions_hidden_listings(self):
        with mock.patch("matching.is_teaser", return_value=True):
            app = self.open_app(view="To review")
        self.assertTrue(any("1 hidden with" in i.value for i in app.info))

    def test_a_job_moved_back_is_never_hidden(self):
        database.save_jobs([{**self.jobs[1], "job_id": "senior", "title": "Senior Data Engineer"}])
        database.save_status("senior", "New")
        app = open_app(long_shots=False, view="To review")
        self.assertIn("Senior Data Engineer", list(app.dataframe[0].value["Title"]))

    def test_a_waiting_draft_beats_a_marked_repost(self):
        database.save_jobs([{**self.jobs[1], "job_id": "repost"}])
        database.save_status("repost", "New")
        resume_requests.add("test-job-2")
        resume_requests.finish(resume_requests.claim_next()["request_id"], "Draft",
                               {"summary": "S", "was_summary": "S", "bullets": [], "skills": []}, b"x")
        self.assertEqual(list(self.open_app(view="Drafts").dataframe[0].value["Title"]), ["Analytics Engineer"])

    def test_undoing_applied_clears_the_record(self):
        database.save_status("test-job-1", "Applied", self.resume)
        database.save_status("test-job-1", "Skipped", self.resume)
        self.assertEqual(database.applications()["test-job-1"],
                         {"status": "Skipped", "resume_file": None, "applied_at": None})

    def test_old_jobs_show_their_real_age(self):
        posted = list(self.open_app().dataframe[0].value["Posted"])
        self.assertNotIn("1 day ago", posted)  # what the site said when the sample was saved
        self.assertTrue(all(int(text.split()[0]) > 30 for text in posted), posted)

    def test_a_teaser_with_a_resume_is_not_hidden(self):
        with mock.patch("matching.is_teaser", return_value=True):
            self.assertEqual(list(self.open_app().dataframe[0].value["Title"]), ["Data Engineer"])

    def test_reposts_show_once(self):
        database.save_jobs([{**self.jobs[0], "job_id": "repost"}])
        self.assertEqual(len(self.open_app().dataframe[0].value), 2)


if __name__ == "__main__":
    unittest.main()
