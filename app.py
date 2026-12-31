"""
app.py: the Job Hunter screen. Start it with:   streamlit run app.py

Step 1: type a location and job titles, see live postings, and click one to see what it asks for.
Step 2: every job gets a match score against your skills (see matching.py).
Step 3: the cert check shows which jobs a certification would help with (see cert_check.py).
Step 5: searches also cover jobs on employers' own sites (see employer_jobs.py).
Results show as cards, which suit a phone, or as a table.
Step 4: read a job's tailored resume and mark the job Applied or Skipped (see database.py).
Step 8: ask for a tailored resume, then approve or discard the draft (see resume_requests.py and writer.py).
"""

import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import streamlit as st
from dotenv import load_dotenv

from certs import CERTS, GOOD_MATCH

import cert_check
import cloud
import database
import employer_jobs
import job_titles
import jobs_api
import matching
import resume_docx
import resume_requests
import search

st.set_page_config(page_title="Job Hunter", page_icon="🔎", layout="wide")
st.title("🔎 Job Hunter")

load_dotenv(Path(__file__).parent / ".env")  # your settings; the online app gets them from Streamlit's secrets
try:
    database.create_tables()
    if database.database_url():
        cloud.fetch_files()
except database.ConnectionProblem as problem:
    st.error(str(problem))
    st.stop()

CARDS_AT_A_TIME = 10
LONG_SHOT_BELOW = 50  # match %
FINISHED = ["Applied", "Skipped"]
VIEWS = ["To review", "Drafts", "Ready to apply", *FINISHED, "All"]

# Your skills: read on every rerun, so saving a new version of the file updates the scores right away
my_skills, skills_file = matching.load_my_skills()
my_years = matching.my_years_of_experience()


# ---------- Small helpers ----------

def format_salary(job):
    """Turn salary numbers into text like '$120k–$150k/yr' or '$45–$60/hr'."""
    low, high, period = job["salary_min"], job["salary_max"], job["salary_period"].upper()
    if not low and not high:
        low, high, period = jobs_api.pay_in_text(job["description"])
    if not low and not high:
        return ""
    unit = {"YEAR": "/yr", "MONTH": "/mo", "WEEK": "/wk", "HOUR": "/hr"}.get(period, "")

    def money(amount):
        if period == "YEAR" and amount >= 1000:
            return f"${amount / 1000:.0f}k"
        return f"${amount:,.0f}"

    if low and high and low != high:
        return f"{money(low)}–{money(high)}{unit}"
    return f"{money(low or high)}{unit}"


def safe_markdown(text):
    """Streamlit reads text between two $ signs as math, which garbles salaries, so escape them.
    Also keep the posting's line breaks."""
    return str(text).replace("$", "\\$").replace("\n", "  \n")


def posted_ago(job):
    """Worked out from the date, because the site's own "2 days ago" was only true on the day it was saved."""
    try:
        posted = datetime.fromisoformat(job["posted_utc"])
    except ValueError:
        return job["posted"]
    days = (datetime.now(timezone.utc) - posted).days
    return "today" if days < 1 else f"{days} day{'s' if days > 1 else ''} ago"


def job_status(job, marked):
    """What you marked the job as. If you haven't, it's Tailored once it has a resume, and New before that."""
    status = marked.get(job["job_id"], {}).get("status")
    if status in FINISHED:
        return status
    return "Tailored" if resume_docx.resumes_for(job) else "New"


def view_of(job_id):
    """The one view a job belongs in, following it from new to applied."""
    if statuses[job_id] in FINISHED:
        return statuses[job_id]
    if requested.get(job_id, {}).get("drafts"):
        return "Drafts"
    return "Ready to apply" if statuses[job_id] == "Tailored" else "To review"


def status_label(job_id):
    return "Resume ready" if statuses[job_id] == "Tailored" else statuses[job_id]


def view_label(view):
    """Counts on the two views that are waiting for you."""
    if view not in ("Drafts", "Ready to apply"):
        return view
    return f"{view} ({sum(view_of(job['job_id']) == view for job in jobs)})"


def without_reposts(jobs, marked):
    """Sites repost the same job under new ids. Keep the one you marked or asked for a resume for,
    or the one that says the most."""
    best = {}
    for job in jobs:
        key = tuple(employer_jobs.simplify(job[part]) for part in ("title", "company", "location"))
        job_id = job["job_id"]
        rank = (marked.get(job_id, {}).get("status") in FINISHED, bool(requested.get(job_id, {}).get("drafts")),
                job_id in marked, job_id in requested, len(job["description"]))
        if key not in best or rank > best[key][0]:
            best[key] = (rank, job)
    return [job for _, job in best.values()]


def headline(job):
    return f"{job['title']} at {job['company']}"


def is_new_today(job):
    """First found in the last 24 hours, by the morning search or by you."""
    found = job.get("first_seen")
    return bool(found) and datetime.now(timezone.utc) - datetime.fromisoformat(found) < timedelta(hours=24)


def is_long_shot(match):
    return match["level"] == "Reach" or (match["score"] is not None and match["score"] < LONG_SHOT_BELOW)


def try_to(action, *args):
    """Run a button's action, remembering any failure so finish_click can show it next to the button.
    Streamlit's own error box would be hidden behind the pop-up."""
    try:
        action(*args)
    except Exception:
        logging.exception("A button in the job details failed")
        st.session_state["click_failed"] = True


def finish_click():
    """After a button in the job details: redraw the list, which closes the pop-up, unless the click failed."""
    if st.session_state.pop("click_failed", False):
        st.error("That didn't work. Try again. If it keeps happening, "
                 "restart the app (online: Manage app → Reboot), then refresh this page.")
    else:
        st.rerun()


def mark(job, status):
    """Runs when you click a status button, before the page redraws."""
    database.save_status(job["job_id"], status, st.session_state.get(f"resume_{job['job_id']}"))
    done = f"Marked {headline(job)} as {status.lower()}." if status in FINISHED else f"Moved {headline(job)} back."
    st.session_state["just_marked"] = (done, job["job_id"])


def ask_for_resume(job):
    resume_requests.add(job["job_id"], st.session_state.get(f"note_{job['job_id']}") or "")
    st.session_state["just_marked"] = ("Requested. Your computer will write it the next time it checks, "
                                       "and then it's under Drafts.", None)


def approve_draft(job, request_id):
    """The job stays open afterwards, because downloading the resume and applying come next."""
    name = resume_requests.approve(request_id, job)
    if name:
        st.session_state[f"resume_{job['job_id']}"] = name  # else an older resume you had picked stays picked
        st.session_state["next_view"] = "Ready to apply"  # where the job is now, so closing it doesn't lose it
    st.session_state["approved"] = ("Approved. Next: download it, open the posting to apply, then mark the job as applied."
                                    if name else "That draft was already handled.")
    # The pop-up redraws without rerunning the whole page, so refresh what it shows
    requested.clear()
    requested.update(resume_requests.by_job())


def discard_draft(job, request_id):
    resume_requests.discard(request_id)
    st.session_state["just_marked"] = ("Draft discarded.", job["job_id"])


def request_label(job_id):
    """What a card says about a resume you asked for."""
    entry = requested.get(job_id)
    if not entry or statuses[job_id] in FINISHED:
        return ""
    if entry["latest"]["status"] in resume_requests.IN_PROGRESS:
        return "✍️ Resume requested"
    if entry["drafts"]:
        return "📝 Draft ready"
    return "⚠️ Resume not written" if entry["latest"]["status"] == "Failed" else ""


@st.cache_data(ttl="12h", show_spinner=False)
def find_employer_jobs(location, radius_miles, date_posted, remote_only):
    """Remembered for 12 hours, so repeat searches don't re-read every employer's page."""
    return employer_jobs.search(location, radius_miles, date_posted, remote_only)


@st.cache_data(max_entries=1, show_spinner=False)
def saved_jobs(version):
    """Every saved job. Kept in memory until the version changes, so each tap doesn't download them all again."""
    return database.all_jobs()


# ---------- Sidebar: search settings and your resume ----------

with st.sidebar:
    st.header("Search")
    location = st.text_input("Location", value="Los Angeles, CA",
                             help="City and state, like Rosemead, CA. Leave blank to search everywhere.")
    radius_miles = st.select_slider("Within (miles)", options=[5, 10, 25, 50, 100], value=25)
    title_set = st.selectbox("Title set", list(job_titles.TITLE_SETS),
                             help="Fills in the titles box below. Edit the sets in job_titles.py.")
    titles_text = st.text_input("Job titles (separate with commas)", value=job_titles.TITLE_SETS[title_set])
    posted_label = st.selectbox("Posted within", list(jobs_api.DATE_POSTED_OPTIONS), index=2)
    remote_only = st.checkbox("Remote only")
    full_time_only = st.checkbox("Full-time only", value=True)
    reuse_saved = st.checkbox(f"Reuse searches from the last {database.REUSE_RESULTS_FOR_HOURS} hours",
                              value=True, help="Saves your free requests. Uncheck to force fresh results.")

    include_employers = st.checkbox("Also search employers' own sites", value=True,
                                    help="Free, and always has the full description. Finds every data engineer, "
                                         "analyst or developer title near your location, not just the titles above.")
    hide_teasers = st.checkbox("Hide listings with almost no description", value=True,
                               help="Some sites repost jobs as a two-sentence teaser.")

    titles = [title.strip() for title in titles_text.split(",") if title.strip()]
    used = database.requests_used_this_month()
    st.caption(f"Each job title costs 1 request. Used this month: **{used} of "
               f"{jobs_api.FREE_MONTHLY_LIMIT}** on the free plan.")
    search_clicked = st.button("Search", type="primary", width="stretch", disabled=not titles)

    st.divider()
    st.header("Your skills")
    if skills_file:
        st.caption(f"Scoring against **{skills_file.name}**: {len(my_skills)} skills found, "
                   f"{my_years} years of experience.")
        with st.expander("Skills found"):
            st.write(", ".join(sorted(my_skills)) or "None found. Check skills.py.")
    else:
        st.warning("Put your resume (.docx) in the job-hunter folder to get match scores.")

    st.divider()
    st.header("Cert check")
    cert_name = st.selectbox("What if I had this cert?", ["None"] + list(CERTS), disabled=not skills_file,
                             help="Adds the cert's skills to yours and re-scores every job. "
                                  "Edit the list in certs.py.")
    if cert_name == "None":
        cert_name = None

filters = {
    "date_posted": jobs_api.DATE_POSTED_OPTIONS[posted_label],
    "radius_miles": radius_miles,
    "remote_only": remote_only,
    "full_time_only": full_time_only,
}

if search_clicked:
    with st.spinner("Searching..."):
        jobs, notes, errors = search.run_search(titles, location, filters, reuse_saved,
                                                 find_employer_jobs if include_employers else None)
    # Remember results so clicking a row (which reruns the script) doesn't lose them
    st.session_state["jobs"] = jobs
    st.session_state["notes"] = notes
    st.session_state["errors"] = errors


# ---------- Results ----------

for error in st.session_state.get("errors", []):
    st.error(error)

jobs = st.session_state.get("jobs")
from_search = jobs is not None
if not from_search:
    jobs = saved_jobs(database.jobs_version()) or None  # pick up where you left off, without using a request
if jobs is None:
    st.info("Pick a location and job titles on the left, then hit **Search**.")
    st.stop()
if not jobs:
    st.warning("No jobs found. Try a bigger radius, a longer 'Posted within', or different titles.")

marked = database.applications()
requested = resume_requests.by_job()
if from_search:
    # A search shouldn't hide jobs you're already working on
    found = {job["job_id"] for job in jobs}
    jobs = jobs + [job for job in saved_jobs(database.jobs_version()) if job["job_id"] not in found
                   and (job["job_id"] in requested or job_status(job, marked) != "New")]
if not jobs:
    st.stop()
jobs = without_reposts(jobs, marked)
statuses = {job["job_id"]: job_status(job, marked) for job in jobs}
if "just_marked" in st.session_state:
    message, moved = st.session_state.pop("just_marked")
    st.toast(message + (f" It's now under {view_of(moved)}." if moved in statuses else ""), duration="long")
# Never hide a job you've marked, or have or asked for a resume for
untouched = {job_id for job_id, status in statuses.items() if status == "New" and job_id not in marked and not request_label(job_id)}
teasers = [job for job in jobs if matching.is_teaser(job) and job["job_id"] in untouched] if hide_teasers else []
jobs = [job for job in jobs if job not in teasers]
if not jobs:
    st.warning(f"All {len(teasers)} jobs found have almost no description. "
               "Uncheck 'Hide listings with almost no description' to see them.")
    st.stop()

if "next_view" in st.session_state:
    st.session_state["view"] = st.session_state.pop("next_view")
view = st.segmented_control("Show", VIEWS, default=None if "view" in st.session_state else "To review",
                            required=True, format_func=view_label, key="view")

# Drawn before anything can stop the page, because Streamlit forgets controls that aren't drawn
show_cert_summary = bool(cert_name and skills_file)
options = st.popover("Sort and layout")
layout = options.segmented_control("Layout", ["Cards", "Table"], default="Cards", required=True, key="layout")
show_long_shots = options.toggle("Show long shots", key="long_shots",
                                 help=f"Jobs below a {LONG_SHOT_BELOW}% match, or senior and lead titles above your level.")
sort_options = ["Best match", "Newest"] + (["Biggest cert gain"] if show_cert_summary else [])
# Set by hand because picking a cert changes the options, which would reset the choice
if st.session_state.get("sort") not in sort_options:
    st.session_state["sort"] = "Best match" if skills_file else "Newest"
else:
    st.session_state["sort"] = st.session_state["sort"]
sort_by = options.radio("Sort by", sort_options, horizontal=True, key="sort")

if view not in ("To review", "All"):
    teasers = []  # they'd only ever be in those two
jobs = [job for job in jobs if view in ("All", view_of(job["job_id"]))]
if not jobs:
    if teasers:
        st.info(f"{len(teasers)} hidden with almost no description. "
                "Uncheck 'Hide listings with almost no description' to see them.")
    st.info({"Drafts": "No drafts to review. Open a job and tap Tailor my resume to get one.",
             "Ready to apply": "Nothing ready yet. Approve a draft and the job moves here."}
            .get(view, f"No jobs under {view}. Pick another view above, or search for more."))
    st.stop()

# Score every job against your skills (None when there's no file to read them from)
matches = [matching.match_job(job, my_skills, my_years) if skills_file else None for job in jobs]
rows = list(zip(jobs, matches))
long_shots = [row for row in rows if row[1] and is_long_shot(row[1]) and row[0]["job_id"] in untouched]
if not show_long_shots:
    rows = [row for row in rows if row not in long_shots]
    if not rows:
        st.info(f"All {len(long_shots)} jobs here are long shots. Turn on 'Show long shots' above to see them.")
        st.stop()
else:
    long_shots = []

st.subheader(f"{len(rows)} job{'' if len(rows) == 1 else 's'}" + (" found" if from_search and view == "To review" else ""))
hidden_note = [] if from_search else ["From earlier searches, so some may have closed"]
hidden_note += [f"{len(long_shots)} long shots hidden"] if long_shots else []
hidden_note += [f"{len(teasers)} hidden with almost no description"] if teasers else []
st.caption(" · ".join(st.session_state.get("notes", []) + hidden_note))

# Step 3: if a cert is picked, score every job again as if you had it
with_cert = {}
if show_cert_summary:
    for job, match in rows:
        with_cert[job["job_id"]] = cert_check.score_with_cert(job, my_skills, my_years, cert_name)
    new_skills = sorted(set(CERTS[cert_name]["skills"]) - my_skills)
    naming = sum(cert_check.mentions_cert(job, cert_name) for job, _ in rows)
    pushed = sum(1 for job, match in rows
                 if match["score"] is not None and match["score"] < GOOD_MATCH <= with_cert[job["job_id"]])
    st.info(f"**{cert_name}** would add these skills you don't list yet: "
            f"{', '.join(new_skills) or 'none, you already list them all'}.  \n"
            f"{naming} of these {len(rows)} jobs name the cert, and it would push **{pushed}** of them "
            f"past a {GOOD_MATCH}% match.")

rows.sort(key=lambda row: row[0]["posted_utc"] or "", reverse=True)  # newest first, which also settles ties below
if sort_by == "Best match" and skills_file:
    # Jobs with no score go last
    rows.sort(key=lambda row: row[1]["score"] if row[1]["score"] is not None else -1, reverse=True)
if sort_by == "Biggest cert gain":
    def cert_gain(row):
        points = cert_check.gain(row[1]["score"], with_cert[row[0]["job_id"]])
        return points if points is not None else -1  # jobs with no score go last
    rows.sort(key=cert_gain, reverse=True)

# ---------- One job's details ----------

def show_checklist(job, resume_text):
    """How many of the posting's requirements this resume meets."""
    items = resume_requests.checklist(job, resume_text, my_years)
    if not items:
        st.caption("This posting doesn't list requirements the app can check.")
        return
    st.markdown(f"**Meets {sum(met for _, met, _ in items)} of {len(items)} requirements**")
    for heading, wanted in (("Must-haves", True), ("Nice-to-haves", False)):
        marks = [f"{'✅' if met else '❌'} {name}" for name, met, is_must in items if is_must == wanted]
        if marks:
            st.markdown(safe_markdown(f"{heading}: " + " · ".join(marks)))


def show_draft(job, request):
    """A draft with what changed from your approved wording, and the two ways to finish it."""
    draft, number = request["draft"], request["request_id"]
    with st.container(border=True):
        written = datetime.fromisoformat(request["requested_at"]).astimezone()
        st.markdown(f"**📝 Draft to review** · requested {written:%b %d, %I:%M %p}")
        if request["note"]:
            st.caption(safe_markdown(f"You asked: {request['note']}"))
        lines = [("Summary", draft["summary"], draft["was_summary"])]
        lines += [("Bullet", bullet["text"], bullet["was"]) for bullet in draft["bullets"]]
        show_checklist(job, "\n".join([text for _, text, _ in lines] + draft["skills"]))
        for kind, text, was in lines:
            st.markdown(f"**{kind}:** {safe_markdown(text)}")
            st.caption("Same as your approved wording" if text == was else safe_markdown(f"Was: {was}"))
        st.markdown("**Skills:** " + safe_markdown(", ".join(draft["skills"])))
        with st.container(horizontal=True):
            if st.button("Approve", key=f"approve_{number}", type="primary", width="stretch",
                         on_click=try_to, args=(approve_draft, job, number)):
                finish_click()
            if st.button("Discard", key=f"discard_{number}", width="stretch",
                         on_click=try_to, args=(discard_draft, job, number)):
                finish_click()


def show_tailoring(job):
    """Drafts waiting for you, then the way to ask for one."""
    job_id = job["job_id"]
    entry = requested.get(job_id, {"latest": None, "drafts": []})
    latest = entry["latest"]
    if latest and latest["status"] in resume_requests.IN_PROGRESS:
        st.info(latest["problem"] or ("Being written now. Check back in a few minutes." if latest["status"] == "Writing"
                                      else "Waiting for your computer, which checks every 15 minutes while it's on."))
    elif latest and latest["status"] == "Failed":
        st.warning(safe_markdown(f"The last resume wasn't written. {latest['problem']}"))
    for request in entry["drafts"]:
        show_draft(job, request)
    if not latest or latest["status"] not in resume_requests.IN_PROGRESS:
        st.text_input("What should it focus on? (optional)", key=f"note_{job_id}", max_chars=300,
                      placeholder="Example: focus more on SQL")
        if st.button("Write a new draft" if entry["drafts"] else "Tailor my resume", key=f"tailor_{job_id}",
                     on_click=try_to, args=(ask_for_resume, job), width="stretch"):
            finish_click()


def show_details(job, match):
    """Everything about one job, in the order you'd use it: does it fit, the resume, apply, mark it."""
    job_id = job["job_id"]
    record = marked.get(job_id, {})
    facts = [job["location"], "Remote" if job["is_remote"] else "", format_salary(job), posted_ago(job),
             match["level"] if match else ""]
    st.markdown(safe_markdown(" · ".join(fact for fact in facts if fact)))

    if match:
        with st.container(horizontal=True):
            asked = match["years_asked"]
            st.metric("Match", f"{match['score']}%" if match["score"] is not None else "Not enough info",
                      help="Must-have skills count double, nice-to-haves count once.")
            st.metric("Experience", f"{asked:g}+ years" if asked else "Not stated",
                      help=f"What the posting asks for. You have about {my_years} years.")
        if not match["years_ok"]:
            st.warning(f"This asks for {asked:g}+ years and you have about {my_years}. "
                       "Still worth applying if you match most of the must-haves.")
        st.markdown("**✅ You have:** " + (", ".join(match["have"]) or "none of the listed skills"))
        st.markdown("**❌ Missing must-haves:** " + (", ".join(match["missing_must"]) or "none"))
        st.markdown("**➕ Missing nice-to-haves:** " + (", ".join(match["missing_nice"]) or "none"))
        if match["score"] is None:
            st.caption("This posting says too little to score. Open the full posting before deciding.")
        if show_cert_summary:
            after = with_cert[job_id]
            covered = sorted(set(CERTS[cert_name]["skills"]) & set(match["missing_must"] + match["missing_nice"]))
            if after is None:
                st.markdown(f"**🎓 With {cert_name}:** this posting doesn't list enough skills to score.")
            else:
                st.markdown(f"**🎓 With {cert_name}:** {after}% ({cert_check.gain(match['score'], after):+d}). "
                            f"It would cover: {', '.join(covered) or 'none of your missing skills here'}.")

    st.markdown("#### Your resume")
    if "approved" in st.session_state:
        st.success(safe_markdown(st.session_state.pop("approved")))
    resumes = {path.name: path for path in resume_docx.resumes_for(job)}
    if resumes:
        names = list(resumes)
        sent = record.get("resume_file")
        chosen = st.selectbox("Resume for this job", names, index=names.index(sent) if sent in names else 0,
                              key=f"resume_{job_id}", help="Newest first. Marking the job Applied records this file.")
        resume_text = matching.read_resume(resumes[chosen])
        show_checklist(job, resume_text)
        with st.expander("Read this resume"):
            st.markdown(safe_markdown(resume_text))
        st.download_button("Download Word file", resumes[chosen].read_bytes(), on_click="ignore",
                           file_name=resume_docx.download_name(resumes[chosen], job), width="stretch")
    if statuses[job_id] not in FINISHED:  # move it back to review first, or the new draft would be hidden
        show_tailoring(job)

    st.markdown("#### Apply")
    if job["apply_link"]:
        st.link_button("Open the posting ↗", job["apply_link"], type="primary", width="stretch")
    # The status is already saved by the time finish_click() runs
    if statuses[job_id] not in FINISHED:
        if st.button("Mark as applied", on_click=try_to, args=(mark, job, "Applied"), key=f"applied_{job_id}",
                     width="stretch"):
            finish_click()
        if st.button("Skip this job", on_click=try_to, args=(mark, job, "Skipped"), key=f"skipped_{job_id}",
                     width="stretch"):
            finish_click()
    else:
        if record.get("applied_at"):
            applied_on = datetime.fromisoformat(record["applied_at"]).astimezone()
            sent_note = f" with {record['resume_file']}" if record["resume_file"] else ""
            st.caption(f"Applied {applied_on:%b %d, %Y}{sent_note}")
        if st.button("Move back to review", on_click=try_to, args=(mark, job, "Tailored" if resumes else "New"),
                     key=f"back_{job_id}", width="stretch"):
            finish_click()

    with st.expander("Full job description"):
        if job["required_tech"]:
            st.markdown("**Must-have tools:** " + safe_markdown(", ".join(job["required_tech"])))
        if job["preferred_tech"]:
            st.markdown("**Nice-to-have tools:** " + safe_markdown(", ".join(job["preferred_tech"])))
        for heading in ("Qualifications", "Responsibilities"):
            if job[heading.lower()]:
                st.markdown(f"**{heading}**")
                st.markdown("\n".join(f"- {safe_markdown(item)}" for item in job[heading.lower()]))
        st.markdown(safe_markdown(job["description"]) or "No description provided.")


# ---------- Cards: one job each, easy to read on a phone ----------

def show_card(job, match):
    job_id = job["job_id"]
    score = f"{match['score']}% match" if match and match["score"] is not None else "No score"
    level = match["level"] if match and match["level"] != "Good fit" else ""
    new = "🆕 New today" if statuses[job_id] == "New" and is_new_today(job) else ""
    status = "" if statuses[job_id] == "New" else status_label(job_id)
    request = request_label(job_id)
    cert = f"{with_cert[job_id]}% with cert" if with_cert.get(job_id) is not None else ""

    def line(*parts):
        return safe_markdown(" · ".join(part for part in parts if part))

    with st.container(border=True, gap="small"):
        st.markdown(f"**{safe_markdown(job['title'])}**  \n{line(job['company'], job['location'])}")
        st.markdown(f"**{score}**" + (" · " + line(new, cert, level, request, status) if new or cert or level or request or status else ""))
        st.caption(line(format_salary(job), posted_ago(job)))
        with st.container(horizontal=True):
            if st.button("Open", key=f"open_{job_id}", type="primary", width="stretch"):
                # A pop-up, so closing it leaves you at the same place in the list
                st.dialog(headline(job), width="large", on_dismiss="rerun")(show_details)(job, match)
            if statuses[job_id] not in FINISHED:
                st.button("Skip", key=f"skip_{job_id}", on_click=mark, args=(job, "Skipped"), width="stretch")


def show_more():
    st.session_state["cards_shown"] = st.session_state.get("cards_shown", CARDS_AT_A_TIME) + CARDS_AT_A_TIME


if layout == "Cards":
    cards_shown = st.session_state.get("cards_shown", CARDS_AT_A_TIME)
    with st.container(width=640):  # keeps cards readable on a wide screen; phones use their full width
        for job, match in rows[:cards_shown]:
            show_card(job, match)
        if len(rows) > cards_shown:
            st.button(f"Show more ({len(rows) - cards_shown} left)", on_click=show_more, width="stretch")
    st.stop()


# ---------- Table: every job at once, with the selected one below ----------

table = pd.DataFrame([
    {
        "Match": match["score"] if match else None,
        **({"With cert": with_cert[job["job_id"]],
            "Gain": cert_check.gain(match["score"], with_cert[job["job_id"]])} if show_cert_summary else {}),
        "Status": request_label(job["job_id"]) or status_label(job["job_id"]),
        "Title": job["title"],
        "Company": job["company"],
        "Level": match["level"] if match else "",
        "Yrs asked": f"{match['years_asked']:g}+" if match and match["years_asked"] else "",
        **({"Names cert": "Yes" if cert_check.mentions_cert(job, cert_name) else ""} if show_cert_summary else {}),
        "Location": job["location"],
        "Remote": "Yes" if job["is_remote"] else "",
        "Posted": posted_ago(job),
        "Salary": format_salary(job),
        "Found on": job["publisher"],
        "Link": job["apply_link"],
    }
    for job, match in rows
])

event = st.dataframe(
    table,
    hide_index=True,
    width="stretch",
    on_select="rerun",
    selection_mode="single-cell",  # a click anywhere on a row; "single-row" only accepts its small checkbox
    column_config={
        "Match": st.column_config.ProgressColumn("Match", min_value=0, max_value=100, format="%d%%",
                                                 help="Share of the job's skills you have. Must-haves "
                                                      "count double. Blank means the posting "
                                                      "says too little to score."),
        "With cert": st.column_config.ProgressColumn("With cert", min_value=0, max_value=100, format="%d%%",
                                                     help="The match score if you also had the cert you picked."),
        "Gain": st.column_config.NumberColumn("Gain", format="+%d"),
        "Link": st.column_config.LinkColumn("Apply", display_text="Open ↗"),
    },
)
st.caption("Click a row to see what that job asks for and how you match.")

if skills_file:
    with st.expander("Compare all certs on these jobs"):
        st.caption(f"Each cert's skills are added to yours one at a time, and every job above is re-scored. "
                   f"Sorted by how many jobs a cert pushes past a {GOOD_MATCH}% match.")
        st.dataframe(pd.DataFrame(cert_check.compare_certs([job for job, _ in rows], my_skills, my_years)),
                     hide_index=True, width="stretch")

selected = event.selection.cells
last_view, last_job = st.session_state.get("table_job", (None, None))
still_listed = [row for row in rows if row[0]["job_id"] == last_job]
if selected:
    job, match = rows[selected[0][0]]
elif still_listed:
    job, match = still_listed[0]  # any change to the table clears the selection, so stay on the job you had open
elif last_view == view:
    st.stop()  # the open job just moved; opening the next one in its place would invite a click on the wrong job
else:
    job, match = rows[0]
st.session_state["table_job"] = (view, job["job_id"])
st.divider()
st.subheader(headline(job))
show_details(job, match)
