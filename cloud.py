"""
cloud.py: copies your resumes and saved jobs from this computer to your online database.

    python cloud.py               sends new or changed resumes, and master_resume.md
    python cloud.py --with-jobs   also sends the jobs, searches and statuses in jobs.db (first time only)

It lists what it will send and waits for you to type yes. The online app calls fetch_files() to get
the resumes back, because its host can wipe files at any restart.
"""

import os
import sqlite3
import sys

import database
import matching
import resume_docx
import resume_facts

SAME_TIME = 1  # seconds; file systems round modified times differently
COLUMNS = {
    "searches": "title, location, filters, searched_at, job_count, raw_response",
    "jobs": "job_id, title, company, location, details, first_seen, last_seen",
    "applications": "job_id, status, resume_file, applied_at, updated_at",
}


def local_path(name):
    """Where a file belongs on disk, or None if it isn't a resume or the facts file."""
    if name == resume_facts.MASTER_PATH.name:
        return matching.APP_FOLDER / name
    if name.endswith(".docx") and not set(name) & set('/\\:'):
        return resume_docx.OUTPUT_FOLDER / name
    return None


def files_online():
    return dict(database.fetch("SELECT name, modified FROM files"))


def files_to_send():
    online = files_online()
    paths = [matching.APP_FOLDER / resume_facts.MASTER_PATH.name, *sorted(resume_docx.OUTPUT_FOLDER.glob("*.docx"))]
    return [path for path in paths if path.exists() and not path.name.startswith("~$")
            and path.stat().st_mtime > online.get(path.name, 0) + SAME_TIME]


def send_files(paths):
    database.write(
        """
        INSERT INTO files (name, modified, content) VALUES (?, ?, ?)
        ON CONFLICT(name) DO UPDATE SET modified = excluded.modified, content = excluded.content
        """,
        [(path.name, path.stat().st_mtime, path.read_bytes()) for path in paths],
    )


def fetch_files():
    """Write any file that's missing here, or newer online."""
    for name, modified in files_online().items():
        path = local_path(name)
        if path is None or (path.exists() and path.stat().st_mtime + SAME_TIME >= modified):
            continue
        content = database.fetch("SELECT content FROM files WHERE name = ?", (name,))[0][0]
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(content)
        os.utime(path, (modified, modified))  # the app shows the newest resume first


def local_rows():
    """Everything in jobs.db, as {table: rows}. Read-only, so the original can't change."""
    conn = sqlite3.connect(f"{database.DB_PATH.as_uri()}?mode=ro", uri=True)
    try:
        return {table: conn.execute(f"SELECT {columns} FROM {table}").fetchall()
                for table, columns in COLUMNS.items()}
    finally:
        conn.close()


def send_rows(tables):
    """All tables go in one transaction, so a dropped connection can't leave half of them online."""
    if any(database.fetch(f"SELECT COUNT(*) FROM {table}")[0][0] for table in COLUMNS):
        raise ValueError("The online database already has data, so nothing was copied from jobs.db.")
    with database.connect() as cursor:
        for table, rows in tables.items():
            marks = ", ".join("?" for _ in COLUMNS[table].split(","))
            cursor.executemany(database.dialect(f"INSERT INTO {table} ({COLUMNS[table]}) VALUES ({marks})"), rows)


def main():
    from dotenv import load_dotenv
    load_dotenv(matching.APP_FOLDER / ".env")
    if not database.database_url():
        sys.exit("DATABASE_URL isn't set in .env, so there's no online database to send to.")
    database.create_tables()

    paths = files_to_send()
    tables = local_rows() if "--with-jobs" in sys.argv else {}
    for path in paths:
        print(f"  file: {path.name}")
    for table, rows in tables.items():
        print(f"  {len(rows)} rows: {table}")
    if not paths and not tables:
        sys.exit("Everything is already online.")
    if input("Send these to your online database? Type yes: ").strip().lower() != "yes":
        sys.exit("Nothing was sent.")
    if tables:
        send_rows(tables)
    send_files(paths)
    print("Done.")


if __name__ == "__main__":
    main()
