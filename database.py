"""
database.py: saves searches, jobs and application statuses.

Where it saves depends on one setting. With DATABASE_URL set, it's a Postgres database online (Neon),
so your phone and computer see the same data. Without it, it's a SQLite file on this computer (jobs.db).

Why save anything?
  1. The free API plan allows 200 requests a month. If you repeat a search within
     a few hours, the app re-reads the saved answer instead of spending a request.
  2. Every job you've ever pulled is kept, so later steps can score them all
     against your resume without calling the API again.
"""

import atexit
import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path

import psycopg
from psycopg_pool import ConnectionPool

DB_PATH = Path(__file__).parent / "jobs.db"
REUSE_RESULTS_FOR_HOURS = 12

TABLES = """
    CREATE TABLE IF NOT EXISTS searches (
        search_id     INTEGER PRIMARY KEY AUTOINCREMENT,
        title         TEXT,
        location      TEXT,
        filters       TEXT,      -- the other search settings, stored as JSON
        searched_at   TEXT,      -- UTC time
        job_count     INTEGER,
        raw_response  TEXT       -- exactly what the API sent back (the "raw" layer)
    );

    CREATE TABLE IF NOT EXISTS jobs (
        job_id      TEXT PRIMARY KEY,
        title       TEXT,
        company     TEXT,
        location    TEXT,
        details     TEXT,        -- the full cleaned job, stored as JSON
        first_seen  TEXT,
        last_seen   TEXT
    );

    CREATE TABLE IF NOT EXISTS applications (
        job_id       TEXT PRIMARY KEY,
        status       TEXT NOT NULL,   -- New, Tailored, Applied or Skipped
        resume_file  TEXT,            -- the exact resume you sent
        applied_at   TEXT,
        updated_at   TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS resume_requests (
        request_id    INTEGER PRIMARY KEY AUTOINCREMENT,
        job_id        TEXT NOT NULL,
        note          TEXT,
        status        TEXT NOT NULL,  -- Waiting, Writing, Draft, Approved, Discarded, Failed
        draft         TEXT,           -- the wording, as JSON
        word_file     BYTEA,          -- copied to files only when you approve
        problem       TEXT,           -- why it failed
        requested_at  TEXT NOT NULL,
        updated_at    TEXT NOT NULL
    );
"""
# Online only: the host doesn't keep files, so resumes are stored next to the jobs (see cloud.py)
FILES_TABLE = """
    CREATE TABLE IF NOT EXISTS files (
        name      TEXT PRIMARY KEY,
        modified  DOUBLE PRECISION NOT NULL,   -- the file's own modified time
        content   BYTEA NOT NULL
    );
"""


class ConnectionProblem(Exception):
    """The online database couldn't be reached."""


# ---------- Connecting ----------

def database_url():
    return os.getenv("DATABASE_URL", "").strip()


@lru_cache
def open_pool(url):
    """Connections are kept open and shared, because opening one online on every tap would feel slow."""
    pool = ConnectionPool(url, min_size=0, max_size=4, max_idle=120, timeout=20, open=True,
                          check=ConnectionPool.check_connection,  # Neon drops connections when it sleeps
                          kwargs={"prepare_threshold": None})     # needed for Neon's pooled address
    atexit.register(pool.close)
    return pool


@contextmanager
def connect():
    """A cursor. Everything done with it is saved together at the end, or not at all if something fails."""
    if database_url():
        with open_pool(database_url()).connection() as conn, conn.cursor() as cursor:
            yield cursor
    else:
        conn = sqlite3.connect(DB_PATH)
        try:
            with conn:
                yield conn.cursor()
        finally:
            conn.close()


def dialect(sql):
    """SQLite marks values with ?, Postgres with %s. The rest of our SQL works in both."""
    return sql.replace("?", "%s") if database_url() else sql


def fetch(sql, values=()):
    with connect() as cursor:
        return cursor.execute(dialect(sql), values).fetchall()


def write(sql, rows):
    """Run one statement for each row of values."""
    with connect() as cursor:
        cursor.executemany(dialect(sql), rows)


@lru_cache
def create_online_tables(url):
    """Once per start of the app is enough."""
    try:
        with connect() as cursor:
            cursor.execute(TABLES.replace("INTEGER PRIMARY KEY AUTOINCREMENT",
                                          "BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY") + FILES_TABLE)
    except psycopg.OperationalError as error:
        raise ConnectionProblem("Couldn't reach the online database. Check DATABASE_URL, or try again in a minute.") \
            from error


def create_tables():
    if database_url():
        create_online_tables(database_url())
    else:
        with connect() as cursor:
            cursor.executescript(TABLES)


# ---------- Searches ----------

def now_utc():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def search_key(title, location, filters):
    """Normalize a search so 'Data Engineer' and 'data engineer ' count as the same search."""
    return title.strip().lower(), location.strip().lower(), json.dumps(filters, sort_keys=True)


def find_recent_search(title, location, filters):
    """Return the saved raw response for the same search in the last few hours, or None."""
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=REUSE_RESULTS_FOR_HOURS)).isoformat(timespec="seconds")
    rows = fetch(
        """
        SELECT raw_response FROM searches
        WHERE title = ? AND location = ? AND filters = ? AND searched_at >= ?
        ORDER BY searched_at DESC
        LIMIT 1
        """,
        (*search_key(title, location, filters), cutoff),
    )
    return rows[0][0] if rows else None


def save_search(title, location, filters, raw_response, job_count):
    """Record one API request and what it returned."""
    write(
        """
        INSERT INTO searches (title, location, filters, searched_at, job_count, raw_response)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        [(*search_key(title, location, filters), now_utc(), job_count, raw_response)],
    )


def last_searched(title, location):
    """When this title was last searched here with any settings, or None."""
    title, location, _ = search_key(title, location, {})
    found = fetch("SELECT MAX(searched_at) FROM searches WHERE title = ? AND location = ?", (title, location))[0][0]
    return datetime.fromisoformat(found) if found else None


def requests_used_this_month():
    """How many API requests this app has made since the 1st of this month (UTC)."""
    month_start = datetime.now(timezone.utc).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return fetch("SELECT COUNT(*) FROM searches WHERE searched_at >= ?",
                 (month_start.isoformat(timespec="seconds"),))[0][0]


# ---------- Jobs ----------

def save_jobs(jobs):
    """Add new jobs; for jobs already saved, refresh their details and 'last seen' time."""
    timestamp = now_utc()
    write(
        """
        INSERT INTO jobs (job_id, title, company, location, details, first_seen, last_seen)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(job_id) DO UPDATE SET
            details = excluded.details,
            last_seen = excluded.last_seen
        """,
        [(job["job_id"], job["title"], job["company"], job["location"], json.dumps(job), timestamp, timestamp)
         for job in jobs if job["job_id"]],
    )


def all_jobs():
    """Every saved job, most recently seen first, with the time it was first found."""
    rows = fetch("SELECT details, first_seen FROM jobs ORDER BY last_seen DESC, job_id")
    return [{**json.loads(details), "first_seen": first_seen} for details, first_seen in rows]


def jobs_version():
    """Changes whenever jobs are saved, so the app knows when to read them all again."""
    return database_url() or str(DB_PATH), *fetch("SELECT COUNT(*), MAX(last_seen) FROM jobs")[0]


# ---------- Applications ----------

def applications():
    """Every job you've marked, as {job_id: {"status", "resume_file", "applied_at"}}."""
    rows = fetch("SELECT job_id, status, resume_file, applied_at FROM applications")
    return {job_id: {"status": status, "resume_file": resume_file, "applied_at": applied_at}
            for job_id, status, resume_file, applied_at in rows}


def save_status(job_id, status, resume_file=None):
    """Mark a job. The resume and date are kept only for Applied, as a record of what you sent and when."""
    timestamp = now_utc()
    applied = status == "Applied"
    write(
        """
        INSERT INTO applications (job_id, status, resume_file, applied_at, updated_at)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(job_id) DO UPDATE SET status = excluded.status, resume_file = excluded.resume_file,
            applied_at = excluded.applied_at, updated_at = excluded.updated_at
        """,
        [(job_id, status, resume_file if applied else None, timestamp if applied else None, timestamp)],
    )
