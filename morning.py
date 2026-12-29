"""
morning.py: the weekday morning search. GitHub runs it on a schedule (see .github/workflows/morning-search.yml).

    python morning.py --dry-run   shows what it would search, without using any requests
    python morning.py             runs it, using 1 request per title

It ends with an error if anything went wrong, because GitHub emails you when a run fails.
"""

import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import database
import employer_jobs
import job_titles
import jobs_api
import search

LOCATION = "Los Angeles, CA"
RADIUS_MILES = 25


def titles_for(day):
    """The titles for a date, or none on weekends."""
    sets = job_titles.MORNING_SETS.get(day.weekday(), [])
    return [title.strip() for name in sets for title in job_titles.TITLE_SETS[name].split(",")]


def window_since(last, now):
    """How far back to look, so nothing is missed since a title's last search, even if a morning was skipped.

    None means it was searched too recently to be worth another request.
    """
    if last is None:
        return "week"
    gap = now - last
    if gap < timedelta(hours=database.REUSE_RESULTS_FOR_HOURS):
        return None
    if gap <= timedelta(hours=26):  # a day, plus room for a late start
        return "today"
    return "3days" if gap <= timedelta(days=3, hours=2) else "week"


def plan(now):
    """Return ([(title, how far back)], titles skipped because the month's requests would run out)."""
    today = now.astimezone(ZoneInfo("America/Los_Angeles")).date()
    windows = [(title, window_since(database.last_searched(title, LOCATION), now)) for title in titles_for(today)]
    wanted = [(title, window) for title, window in windows if window]
    left = max(0, jobs_api.FREE_MONTHLY_LIMIT - database.requests_used_this_month())
    return wanted[:left], [title for title, _ in wanted[left:]]


def main():
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).parent / ".env")
    if os.getenv("CI") and not database.database_url():
        sys.exit("DATABASE_URL isn't set, so the results would be lost when this machine shuts down.")
    database.create_tables()

    searches, over_limit = plan(datetime.now(timezone.utc))
    for title, window in searches:
        print(f"{title}: posted within {window}")
    if "--dry-run" in sys.argv:
        print("Nothing was searched.")
        return

    before = {job["job_id"] for job in database.all_jobs()}
    settings = {"radius_miles": RADIUS_MILES, "remote_only": False, "full_time_only": True}
    problems = [f"Skipped, monthly requests used up: {', '.join(over_limit)}"] if over_limit else []
    for title, window in searches:
        _, notes, errors = search.run_search([title], LOCATION, {**settings, "date_posted": window}, reuse_saved=False)
        print("\n".join(notes))
        if errors:
            problems += errors
            break  # a bad key or used-up quota would only repeat
    # Free, so always look back a week. It runs even when the job API is down.
    _, notes, errors = search.run_search([], LOCATION, {**settings, "date_posted": "week"}, reuse_saved=False,
                                         search_employers=employer_jobs.search)
    print("\n".join(notes))
    problems += errors

    new = [job for job in database.all_jobs() if job["job_id"] not in before]
    print(f"{len(new)} new jobs saved. Requests used this month: {database.requests_used_this_month()}")
    if problems:
        sys.exit("\n".join(problems))


if __name__ == "__main__":
    main()
