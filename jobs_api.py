"""
jobs_api.py: gets job listings from the JSearch API (by OpenWeb Ninja).

JSearch reads Google for Jobs, which collects postings from LinkedIn, Indeed,
Glassdoor, ZipRecruiter and company career sites, so one search covers all of them.
Docs: https://openwebninja.com/api/jsearch
"""

import os
import re

import requests

SEARCH_URL = "https://api.openwebninja.com/jsearch/search-v2"
FREE_MONTHLY_LIMIT = 200  # the free plan's hard limit on requests per month

# What each "Posted within" choice means to the API
DATE_POSTED_OPTIONS = {
    "Today": "today",
    "Last 3 days": "3days",
    "Last 7 days": "week",
    "Last 30 days": "month",
    "Any time": "all",
}


# "$115,000 - $125,000", "$135K-$200K", "$147,000/year to $208,000/year", "$45 to $60 per hour"
PAY_RANGE = re.compile(r"\$\s?(\d[\d,]*(?:\.\d+)?)\s?(k)?(?:\s?(?:/|per )\s?\w+)?\s*(?:-|–|—|to)\s*"
                       r"\$?\s?(\d[\d,]*(?:\.\d+)?)\s?(k)?\b", re.IGNORECASE)


class JobSearchError(Exception):
    """Something went wrong talking to the API. The message is safe to show on screen."""


def search_jobs(title, location, date_posted="week", radius_miles=25,
                remote_only=False, full_time_only=True):
    """Run ONE search (uses one API request).

    Returns two things:
      jobs     - a list of cleaned-up job dictionaries (see clean_job below)
      raw_text - exactly what the API sent back, so it can be saved and re-read later
    """
    api_key = os.getenv("JSEARCH_API_KEY", "").strip()
    if not api_key:
        raise JobSearchError("No API key found. Put JSEARCH_API_KEY in your .env file (see README step 3).")

    # JSearch wants the location inside the search text, like "data engineer in Los Angeles, CA"
    query = f"{title} in {location}" if location else title

    params = {"query": query, "country": "us", "date_posted": date_posted}
    if location and radius_miles:
        params["radius"] = round(radius_miles * 1.609)  # the API measures distance in kilometers
    if remote_only:
        params["work_from_home"] = "true"
    if full_time_only:
        params["employment_types"] = "FULLTIME"

    # Job APIs are sometimes slow, so wait up to 90 seconds and try a second time before giving up
    response = None
    for attempt in (1, 2):
        try:
            response = requests.get(SEARCH_URL, headers={"x-api-key": api_key}, params=params, timeout=90)
            break
        except requests.Timeout:
            if attempt == 2:
                raise JobSearchError("The job API took too long to answer (tried twice). "
                                     "Try again in a few minutes.")
        except requests.RequestException as error:
            raise JobSearchError(f"Couldn't reach the job API: {error}") from error

    if response.status_code in (401, 403):
        raise JobSearchError("The API key was rejected. Double-check JSEARCH_API_KEY in your .env file.")
    if response.status_code == 429:
        raise JobSearchError("You've hit the API's request limit. Your saved results still work.")
    if response.status_code != 200:
        raise JobSearchError(f"The job API returned an error ({response.status_code}): {response.text[:300]}")

    try:
        payload = response.json()
    except ValueError as error:
        raise JobSearchError("The job API sent back something that isn't JSON.") from error

    jobs = [clean_job(raw_job) for raw_job in extract_job_list(payload)]
    return jobs, response.text


def extract_job_list(payload):
    """Pull the list of jobs out of an API response.

    The jobs live under "data". Depending on the API version, "data" is either the list
    itself, or an object that holds the list next to a "cursor" for the next page.
    """
    data = payload.get("data")
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for key in ("jobs", "data", "results"):
            if isinstance(data.get(key), list):
                return data[key]
    return []


def clean_job(raw):
    """Keep only the fields this app uses, under friendlier names.

    Anything the posting doesn't include comes back empty instead of crashing the app.
    """
    highlights = raw.get("job_highlights")
    if not isinstance(highlights, dict):
        highlights = {}

    location = raw.get("job_location") or ", ".join(
        part for part in (raw.get("job_city"), raw.get("job_state")) if part
    )

    return {
        "job_id": raw.get("job_id") or "",
        "title": raw.get("job_title") or "",
        "company": raw.get("employer_name") or "",
        "location": location,
        "is_remote": bool(raw.get("job_is_remote")),
        "posted": raw.get("job_posted_at") or "",  # e.g. "2 days ago"
        "posted_utc": raw.get("job_posted_at_datetime_utc") or "",
        "salary_min": raw.get("job_min_salary"),
        "salary_max": raw.get("job_max_salary"),
        "salary_period": raw.get("job_salary_period") or "",
        "apply_link": raw.get("job_apply_link") or "",
        "publisher": raw.get("job_publisher") or "",  # where it was posted, e.g. LinkedIn
        "description": raw.get("job_description") or "",
        "qualifications": as_list(highlights.get("Qualifications")),
        "responsibilities": as_list(highlights.get("Responsibilities")),
        "required_tech": as_list(raw.get("required_technologies")),
        "preferred_tech": as_list(raw.get("preferred_technologies")),
        "experience_years": raw.get("required_experience_years"),
        "seniority": raw.get("seniority_level") or "",
    }


def pay_in_text(text):
    """The first believable pay range written in a description, as (low, high, period), or (None, None, "")."""
    for low, low_k, high, high_k in PAY_RANGE.findall(text):
        low, high = float(low.replace(",", "")), float(high.replace(",", ""))
        if low_k or high_k:  # in "$135-200K" the K covers both
            low, high = (n * 1000 if n < 1000 else n for n in (low, high))
        if 30_000 <= low <= high <= 900_000:
            return low, high, "YEAR"
        if 15 <= low <= high <= 300:
            return low, high, "HOUR"
    return None, None, ""


def as_list(value):
    """Turn None, a single string, or a comma-separated string into a list of strings."""
    if not value:
        return []
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    return [part.strip() for part in str(value).split(",") if part.strip()]
