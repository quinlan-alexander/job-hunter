"""
search.py: runs a search and saves what it finds. Used by the screen (app.py) and the morning search (morning.py).
"""

import json

import database
import employer_jobs
import jobs_api


def run_search(titles, location, filters, reuse_saved, search_employers=None):
    """Search each job title, reusing a recent saved search when allowed, then employers' own sites.

    search_employers is employer_jobs.search or a version of it that remembers results; None skips those sites.
    Returns (jobs, notes, errors).
    """
    jobs_by_id = {}
    notes = []
    errors = []

    for title in titles:
        saved_raw = database.find_recent_search(title, location, filters) if reuse_saved else None
        try:
            if saved_raw:
                raw_jobs = jobs_api.extract_job_list(json.loads(saved_raw))
                jobs = [jobs_api.clean_job(raw_job) for raw_job in raw_jobs]
                notes.append(f"**{title}**: {len(jobs)} jobs, reused from a recent search (no request used)")
            else:
                jobs, raw_text = jobs_api.search_jobs(title, location, **filters)
                database.save_search(title, location, filters, raw_text, len(jobs))
                notes.append(f"**{title}**: {len(jobs)} jobs (used 1 request)")
        except jobs_api.JobSearchError as error:
            # Problems like a bad key or a used-up quota would just repeat for the
            # remaining titles, so stop here and keep whatever was already found.
            errors.append(str(error))
            break

        database.save_jobs(jobs)
        for job in jobs:
            # The same posting can show up under two titles; keep it once.
            jobs_by_id[job["job_id"] or job["apply_link"]] = job

    found = list(jobs_by_id.values())
    if search_employers and location:
        try:
            direct, unreadable = search_employers(location, filters["radius_miles"], filters["date_posted"],
                                                  filters["remote_only"])
            database.save_jobs(direct)
            found = employer_jobs.drop_copies(found, direct) + direct
            note = f"**Employer sites**: {len(direct)} jobs (free)"
            notes.append(note + (f", {unreadable} more were closed or unreadable" if unreadable else ""))
        except employer_jobs.EmployerSearchError as error:
            errors.append(str(error))

    newest_first = sorted(found, key=lambda job: job["posted_utc"], reverse=True)
    return newest_first, notes, errors
