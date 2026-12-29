"""
employer_jobs.py: Step 5. Finds jobs posted on employers' own sites. Free, with no API key.

How it works, in plain terms:
  1. Download a public index of about a million open jobs, rebuilt daily from the hiring systems
     employers use (Greenhouse, Lever, Workday and others). It has titles and places, no descriptions.
     The data-related titles are kept in employer_index.json and reused for 12 hours.
  2. Keep the jobs near you that are new enough.
  3. Read each full description from the employer. Postings that have been taken down are dropped.

Index: https://github.com/Riley-Dorrington/job-board-aggregator (free for non-commercial use)
"""

import gzip
import html
import json
import math
import re
import statistics
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import requests

INDEX_URL = "https://riley-dorrington.github.io/job-board-data/data/chunks/"
INDEX_PATH = Path(__file__).parent / "employer_index.json"
REUSE_INDEX_FOR_HOURS = 12
HEADERS = {"User-Agent": "job-hunter (personal job search)"}

DATA_WORDS = re.compile(r"\b(data|analytics|etl|elt|bi|business intelligence|sql|database|reporting)\b", re.IGNORECASE)
ROLE_WORDS = re.compile(r"\b(engineer|engineering|analyst|developer)\b", re.IGNORECASE)
NOT_DATA_JOBS = re.compile(r"\bdata cent(er|re)s?\b|\bdata entry\b", re.IGNORECASE)

# Only these sites are ever contacted, whatever links the index contains
JOB_SITES = ("greenhouse.io", "lever.co", "ashbyhq.com", "myworkdayjobs.com", "paylocity.com", "bamboohr.com",
             "workable.com")

MAX_AGE_DAYS = {"today": 1, "3days": 3, "week": 7, "month": 30, "all": None}


class EmployerSearchError(Exception):
    """Something went wrong reading the index. The message is safe to show on screen."""


# ---------- The index ----------

def is_data_job(title):
    return bool(DATA_WORDS.search(title) and ROLE_WORDS.search(title) and not NOT_DATA_JOBS.search(title))


def on_a_job_site(url):
    host = urlparse(url).hostname or ""
    return url.startswith("https://") and any(host == site or host.endswith("." + site) for site in JOB_SITES)


def read_chunk(name):
    response = requests.get(INDEX_URL + name, headers=HEADERS, timeout=60)
    response.raise_for_status()
    return json.loads(gzip.decompress(response.content))


def download_index():
    """Return {"fetched_at", "jobs", "places"}. Places maps a location's text to its map coordinates."""
    manifest = requests.get(INDEX_URL + "jobs_manifest.json", headers=HEADERS, timeout=30)
    manifest.raise_for_status()
    jobs, places = [], {}
    with ThreadPoolExecutor(4) as pool:
        for chunk in pool.map(read_chunk, manifest.json()["chunks"]):
            for job in chunk:
                place, coords = job.get("location"), job.get("coords")
                if isinstance(place, str) and coords:
                    places[place.strip().lower()] = coords
                if is_data_job(job.get("title") or "") and on_a_job_site(job.get("url") or ""):
                    jobs.append({key: job.get(key) for key in
                                 ("title", "company", "location", "coords", "url", "ats", "remote", "first_seen")})
    return {"fetched_at": datetime.now(timezone.utc).isoformat(), "jobs": jobs, "places": places}


def load_index():
    """The saved index if it's recent, otherwise a fresh one. Falls back to the old one if the site is down."""
    saved = None
    if INDEX_PATH.exists():
        saved = json.loads(INDEX_PATH.read_text(encoding="utf-8"))
        age = datetime.now(timezone.utc) - datetime.fromisoformat(saved["fetched_at"])
        if age < timedelta(hours=REUSE_INDEX_FOR_HOURS):
            return saved
    try:
        index = download_index()
    except (requests.RequestException, OSError, ValueError, KeyError) as error:
        if saved:
            return saved
        raise EmployerSearchError(f"Couldn't download the employer job index: {error}") from error
    INDEX_PATH.write_text(json.dumps(index), encoding="utf-8")
    return index


# ---------- Which jobs are near you and new enough ----------

def miles_between(a, b):
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 3959 * 2 * math.asin(math.sqrt(h))


def find_center(location, places):
    """Coordinates for a place like 'Los Angeles, CA', or None."""
    wanted = location.strip().lower()
    found = [coords for place, coords in places.items() if place == wanted or place.startswith(wanted + ",")]
    if not found:
        return None
    return [statistics.median(c[0] for c in found), statistics.median(c[1] for c in found)]


def nearby_jobs(index, location, radius_miles, date_posted, remote_only=False, now=None):
    """Index entries within the radius and age limit, newest first."""
    center = find_center(location, index["places"])
    if center is None:
        raise EmployerSearchError(f"Employer sites skipped: '{location}' isn't in the index. Try City, ST.")
    near = {place for place, coords in index["places"].items() if miles_between(center, coords) <= radius_miles}

    def is_near(job):
        if job["coords"]:
            return miles_between(center, job["coords"]) <= radius_miles
        # Jobs open in several cities have no coordinates, so check each city by name
        return any(part.strip().lower() in near for part in re.split(r"[;|•]", str(job["location"] or "")))

    days = MAX_AGE_DAYS[date_posted]
    oldest = ((now or datetime.now(timezone.utc)) - timedelta(days=days)).isoformat() if days else ""
    chosen = {job["url"]: job for job in index["jobs"]
              if (job["first_seen"] or "") >= oldest and is_near(job) and (job["remote"] or not remote_only)}
    return sorted(chosen.values(), key=lambda job: job["first_seen"] or "", reverse=True)


# ---------- Reading the full posting ----------

def to_text(markup):
    """HTML to plain text, keeping line breaks so lists stay readable."""
    text = html.unescape(markup or "")
    text = re.sub(r"<li[^>]*>", "\n• ", text)
    text = re.sub(r"<br\s*/?>|</(p|div|h\d|ul|ol)>", "\n", text)
    text = html.unescape(re.sub(r"<[^>]+>", " ", text)).replace("\xa0", " ")
    lines = (re.sub(r"\s+", " ", line).strip() for line in text.splitlines())
    return "\n".join(line for line in lines if line)


def get(url):
    """Fetch a page, or None if the posting is gone or the site can't be reached."""
    try:
        response = requests.get(url, headers=HEADERS, timeout=20)
        return response if response.ok else None
    except requests.RequestException:
        return None


def allowed_by_robots(url):
    """Follow each site's own rules about which pages programs may read."""
    parts = urlparse(url)
    response = get(f"https://{parts.hostname}/robots.txt")
    if response is None:
        return True  # no rules published
    rules = RobotFileParser()
    rules.parse(response.text.splitlines())
    return rules.can_fetch(HEADERS["User-Agent"], url)


def read_job_page(url):
    """(company name, description) from the summary most job pages include for search engines."""
    response = get(url) if allowed_by_robots(url) else None
    for block in re.findall(r'<script[^>]*application/ld\+json[^>]*>(.*?)</script>',
                            response.text if response else "", re.DOTALL | re.IGNORECASE):
        try:
            data = json.loads(block, strict=False)
        except ValueError:
            continue
        for item in data if isinstance(data, list) else [data]:
            if isinstance(item, dict) and item.get("@type") == "JobPosting":
                employer = item.get("hiringOrganization")
                name = employer.get("name") if isinstance(employer, dict) else employer
                return name, to_text(item.get("description"))
    return None, ""


def read_posting(entry):
    """(company name, description) from the employer. The description is empty if the job is gone."""
    slug, job_id = entry["company"], urlparse(entry["url"]).path.rstrip("/").split("/")[-1]
    if entry["ats"] == "Greenhouse":
        response = get(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs/{job_id}")
        data = response.json() if response else {}
        return data.get("company_name"), to_text(data.get("content"))
    if entry["ats"] == "Lever":
        response = get(f"https://api.lever.co/v0/postings/{slug}/{job_id}")
        data = response.json() if response else {}
        lists = "".join(f"<p>{part['text']}</p>{part['content']}" for part in data.get("lists", []))
        return None, to_text(f"{data.get('description', '')}{lists}{data.get('additional', '')}")
    if entry["ats"] == "Ashby":
        response = get(f"https://api.ashbyhq.com/posting-api/job-board/{slug}")
        for job in response.json().get("jobs", []) if response else []:
            if job["id"] == job_id:
                return None, to_text(job.get("descriptionHtml"))
        return None, ""
    if entry["ats"] == "Workable":
        page = get(entry["url"])  # the short link leads to .../company-name/j/CODE
        account = urlparse(page.url).path.strip("/").split("/")[0] if page else ""
        response = get(f"https://apply.workable.com/api/v1/widget/accounts/{account}?details=true")
        data = response.json() if response else {}
        for job in data.get("jobs", []):
            if job["shortcode"] == job_id:
                return data.get("name"), to_text(job.get("description"))
        return None, ""
    if entry["ats"] == "BambooHR":
        response = get(f"https://{urlparse(entry['url']).hostname}/careers/{job_id}/detail")
        data = response.json()["result"]["jobOpening"] if response else {}
        return None, to_text(data.get("description"))
    return read_job_page(entry["url"])


def to_job(entry):
    """The same shape as jobs_api.clean_job(), or None if the posting can't be read."""
    try:
        company, description = read_posting(entry)
    except (ValueError, KeyError, TypeError, AttributeError):
        return None  # one odd posting shouldn't stop the search
    if not description:
        return None
    days = (datetime.now(timezone.utc) - datetime.fromisoformat(entry["first_seen"].replace("Z", "+00:00"))).days
    return {
        "job_id": entry["url"],
        "title": entry["title"].strip(),
        "company": company or entry["company"].replace("-", " ").title(),
        "location": entry["location"] or "",
        "is_remote": bool(entry["remote"]),
        "posted": "today" if days < 1 else f"{days} day{'s' if days > 1 else ''} ago",
        "posted_utc": entry["first_seen"],
        "salary_min": None, "salary_max": None, "salary_period": "",
        "apply_link": entry["url"],
        "publisher": "Employer site",
        "description": description,
        "qualifications": [], "responsibilities": [], "required_tech": [], "preferred_tech": [],
        "experience_years": None,
        "seniority": "",
    }


def search(location, radius_miles=25, date_posted="week", remote_only=False):
    """Every data job on employer sites near a place. Returns (jobs, number that couldn't be read)."""
    entries = nearby_jobs(load_index(), location, radius_miles, date_posted, remote_only)
    with ThreadPoolExecutor(4) as pool:  # gentle on the employers' sites
        jobs = [job for job in pool.map(to_job, entries) if job]
    return jobs, len(entries) - len(jobs)


# ---------- Combining with the job API's results ----------

def simplify(text):
    return re.sub(r"[^a-z0-9]", "", text.lower())


def drop_copies(api_jobs, employer_jobs):
    """API results without the ones that are also on the employer's own site."""
    def is_copy(job):
        company, title = simplify(job["company"]), simplify(job["title"])
        for other in employer_jobs:
            theirs = simplify(other["company"])
            same_company = company and theirs and (company.startswith(theirs) or theirs.startswith(company))
            if same_company and title == simplify(other["title"]):
                return True
        return False
    return [job for job in api_jobs if not is_copy(job)]
