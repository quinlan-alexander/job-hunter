"""
resume_requests.py: tracks each tailored resume you ask for in the app, from request to approval.

    Waiting -> Writing -> Draft -> Approved or Discarded
                       -> Failed (couldn't be written, or broke the fact check)

The app adds requests and approves drafts. writer.py, on your computer, does the writing.
Every version stays in the table, but a Word file joins your resumes only when you approve it.
"""

import json
import os
import time
from datetime import datetime, timedelta, timezone

import database
import matching
import resume_docx

STUCK_AFTER = timedelta(minutes=30)  # a request still "Writing" after this was interrupted
IN_PROGRESS = ("Waiting", "Writing")


# ---------- Used by the app ----------

def add(job_id, note=""):
    """Ask for a resume. Does nothing if one is already on its way, so a double tap can't ask twice."""
    timestamp = database.now_utc()
    database.write(
        """
        INSERT INTO resume_requests (job_id, note, status, requested_at, updated_at)
        SELECT ?, ?, 'Waiting', ?, ?
        WHERE NOT EXISTS (SELECT 1 FROM resume_requests WHERE job_id = ? AND status IN ('Waiting', 'Writing'))
        """,
        [(job_id, note.strip(), timestamp, timestamp, job_id)],
    )


def by_job():
    """What to show for each job: {job_id: {"latest": its newest request, "drafts": waiting for you, newest first}}."""
    rows = database.fetch("""
        SELECT request_id, job_id, note, status, draft, problem, requested_at
        FROM resume_requests ORDER BY request_id DESC
    """)
    found = {}
    for request_id, job_id, note, status, draft, problem, requested_at in rows:
        request = {"request_id": request_id, "note": note, "status": status, "problem": problem,
                   "requested_at": requested_at, "draft": json.loads(draft) if draft else None}
        entry = found.setdefault(job_id, {"latest": request, "drafts": []})
        if status == "Draft":
            entry["drafts"].append(request)
    return found


def approve(request_id, job):
    """Turn a draft into a ready resume. Returns its file name, or None if it was already dealt with."""
    path = resume_docx.new_path(job)
    modified = time.time()
    with database.connect() as cursor:  # one transaction: approved and saved, or neither
        cursor.execute(database.dialect("SELECT word_file FROM resume_requests WHERE request_id = ? AND status = 'Draft'"),
                       (request_id,))
        found = cursor.fetchone()
        if found is None:
            return None
        content = bytes(found[0])
        # You picked this one, so the job's other drafts are closed
        cursor.execute(database.dialect("""
            UPDATE resume_requests
            SET status = CASE WHEN request_id = ? THEN 'Approved' ELSE 'Discarded' END, updated_at = ?
            WHERE job_id = ? AND status = 'Draft'
        """), (request_id, database.now_utc(), job["job_id"]))
        if database.database_url():
            cursor.execute("INSERT INTO files (name, modified, content) VALUES (%s, %s, %s)",
                           (path.name, modified, content))
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(content)
    os.utime(path, (modified, modified))
    return path.name


def discard(request_id):
    database.write("UPDATE resume_requests SET status = 'Discarded', updated_at = ? "
                   "WHERE request_id = ? AND status = 'Draft'", [(database.now_utc(), request_id)])


# ---------- Used by writer.py ----------

def restart_stuck():
    """Put back requests that were cut off, for example because the computer shut down mid-draft."""
    cutoff = (datetime.now(timezone.utc) - STUCK_AFTER).isoformat(timespec="seconds")
    database.write("UPDATE resume_requests SET status = 'Waiting', updated_at = ? "
                   "WHERE status = 'Writing' AND updated_at < ?", [(database.now_utc(), cutoff)])


def claim_next():
    """Take the oldest waiting request, or None. Two writers running at once can't take the same one."""
    waiting = database.fetch("SELECT request_id, job_id, note FROM resume_requests "
                             "WHERE status = 'Waiting' ORDER BY request_id")
    for request_id, job_id, note in waiting:
        with database.connect() as cursor:
            cursor.execute(database.dialect("UPDATE resume_requests SET status = 'Writing', problem = NULL, "
                                            "updated_at = ? WHERE request_id = ? AND status = 'Waiting'"),
                           (database.now_utc(), request_id))
            if cursor.rowcount == 1:
                return {"request_id": request_id, "job_id": job_id, "note": note or ""}
    return None


def previous_draft(job_id):
    """The newest version you haven't discarded, so a note like "shorter" has something to change."""
    rows = database.fetch("SELECT draft FROM resume_requests WHERE job_id = ? AND status IN ('Draft', 'Approved') "
                          "ORDER BY request_id DESC LIMIT 1", (job_id,))
    return json.loads(rows[0][0]) if rows else None


def finish(request_id, status, draft=None, word_file=None, problem=None):
    database.write(
        """
        UPDATE resume_requests SET status = ?, draft = ?, word_file = ?, problem = ?, updated_at = ?
        WHERE request_id = ?
        """,
        [(status, json.dumps(draft) if draft else None, word_file, problem, database.now_utc(), request_id)],
    )


# ---------- The checklist ----------

def checklist(job, resume_text, my_years):
    """What the posting asks for and whether this resume shows it, as [(requirement, met, is a must-have)]."""
    must_haves, nice_to_haves = matching.job_skills(job)
    shown = matching.find_skills(resume_text)
    items = [(skill, skill in shown, True) for skill in sorted(must_haves)]
    years = matching.years_asked(job)
    if years:
        items.append((f"{years:g}+ years of experience", my_years >= years, True))
    items += [(skill, skill in shown, False) for skill in sorted(nice_to_haves)]
    return sorted(items, key=lambda item: (not item[2], not item[1]))  # must-haves first, then what's met
