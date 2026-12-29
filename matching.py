"""
matching.py: Step 2. Scores every job against your skills.

How it works, in plain terms:
  1. Read master_resume.md (or your .docx resume if there isn't one) and list which skills from
     skills.py appear in it.
  2. For each job, list the skills it asks for, split into must-haves and nice-to-haves.
  3. Match % = how many of those you have. Must-haves count double. Postings that say too little
     get no score, because one matching skill out of one isn't a real 100%.
  4. Also check the years of experience asked for, and whether the title is above or below your level.

The same find_skills() function reads your facts and the job postings,
so both sides are always judged by the same rules.
"""

import re
from datetime import date
from pathlib import Path

from docx import Document

import resume_facts
from skills import CASE_SENSITIVE, SKILLS

APP_FOLDER = Path(__file__).parent
CAREER_START = date(2023, 2, 1)  # your first full-time data job (LAUSD, Feb 2023)

# Below either of these, a posting says too little to score
MIN_WORDS = 100  # search sites often pass along only a two-sentence teaser, which runs 45 to 85 words
MIN_SKILLS = 3

# A qualification line with one of these words is a nice-to-have, not a must-have
PREFERRED_WORDS = re.compile(r"prefer|nice[- ]to[- ]have|\bplus\b|bonus|desired|familiarity", re.IGNORECASE)

# Finds "3 years", "3+ years", "3-5 years", "3 to 5 years" and keeps the first number
YEARS_PATTERN = re.compile(r"(\d{1,2})\s*\+?\s*(?:(?:-|–|to)\s*\d{1,2}\s*)?\+?\s*years?", re.IGNORECASE)

ABOVE_YOUR_LEVEL = re.compile(r"\b(staff|lead|principal|architect|manager|director|head of)\b", re.IGNORECASE)
SENIOR = re.compile(r"\b(senior|sr\.?)\b", re.IGNORECASE)
BELOW_YOUR_LEVEL = re.compile(r"\b(intern|internship|junior|jr\.?|entry[- ]level)\b", re.IGNORECASE)


def compile_skill_patterns():
    """Turn the text patterns in skills.py into ready-to-use regular expressions."""
    compiled = {}
    for skill, patterns in SKILLS.items():
        flags = 0 if skill in CASE_SENSITIVE else re.IGNORECASE
        compiled[skill] = [re.compile(pattern, flags) for pattern in patterns]
    return compiled


SKILL_PATTERNS = compile_skill_patterns()


def find_skills(text):
    """Return the set of skill names that appear anywhere in the text."""
    found = set()
    for skill, patterns in SKILL_PATTERNS.items():
        if any(pattern.search(text) for pattern in patterns):
            found.add(skill)
    return found


# ---------- Your side: the resume ----------

def find_resume_file():
    """The newest .docx file in the job-hunter folder, or None.

    Files starting with ~$ are skipped: Word creates those temporarily while a document is open.
    """
    candidates = [path for path in APP_FOLDER.glob("*.docx") if not path.name.startswith("~$")]
    if not candidates:
        return None
    return max(candidates, key=lambda path: path.stat().st_mtime)


def read_resume(path):
    """All the text in a .docx file, including any tables."""
    document = Document(path)
    lines = [paragraph.text for paragraph in document.paragraphs]
    for table in document.tables:
        for row in table.rows:
            lines.extend(cell.text for cell in row.cells)
    return "\n".join(lines)


def skills_in_facts(master):
    """Your skills according to master_resume.md. "Learning" and "Don't claim" items don't count."""
    return find_skills("\n".join([", ".join(master["skills"])] + [b["facts"] for b in master["bullets"]]))


def load_my_skills():
    """Return (your skills, the file they came from), or (empty set, None) with no file to read."""
    master_file = APP_FOLDER / resume_facts.MASTER_PATH.name
    if master_file.exists():
        return skills_in_facts(resume_facts.load(master_file)), master_file
    resume_file = find_resume_file()
    if resume_file:
        return find_skills(read_resume(resume_file)), resume_file
    return set(), None


def my_years_of_experience(today=None):
    today = today or date.today()
    return round((today - CAREER_START).days / 365.25, 1)


# ---------- The job's side ----------

def job_skills(job):
    """Split the skills a job asks for into (must_haves, nice_to_haves)."""
    must_text = [job["title"]] + list(job["required_tech"])
    nice_text = list(job["preferred_tech"])
    for line in job["qualifications"]:
        if PREFERRED_WORDS.search(line):
            nice_text.append(line)
        else:
            must_text.append(line)

    must_haves = find_skills("\n".join(must_text))
    nice_to_haves = find_skills("\n".join(nice_text)) - must_haves

    if not has_requirements_list(job):
        # Use every skill the description mentions
        must_haves |= find_skills(job["description"]) - nice_to_haves
    return must_haves, nice_to_haves


def has_requirements_list(job):
    """True if the API sent the must-haves separately, with at least one skill we know."""
    must_lines = [line for line in job["qualifications"] if not PREFERRED_WORDS.search(line)]
    return bool(find_skills("\n".join(job["required_tech"] + must_lines)))


def years_asked(job):
    """Years of experience the job asks for, or None if it doesn't say.

    Uses the API's own number when there is one. Otherwise it looks for sentences that
    mention "experience" and takes the biggest number of years in them.
    """
    try:
        value = float(job.get("experience_years") or 0)
    except (TypeError, ValueError):
        value = 0
    if value > 0:
        return value

    sentences = list(job["qualifications"]) + re.split(r"(?<=[.!?])\s+|\n", job["description"])
    numbers = []
    for sentence in sentences:
        if "experience" in sentence.lower():
            numbers += [int(n) for n in YEARS_PATTERN.findall(sentence) if 0 < int(n) <= 15]
    return float(max(numbers)) if numbers else None


def level_check(title):
    """'Reach', 'Below your level' or 'Good fit', based on the job title.

    Senior Data Analyst counts as a good fit (you're there on the analyst track),
    but Senior Data Engineer is a reach (you'd be new to the title).
    """
    if ABOVE_YOUR_LEVEL.search(title):
        return "Reach"
    if SENIOR.search(title) and "analyst" not in title.lower():
        return "Reach"
    if BELOW_YOUR_LEVEL.search(title):
        return "Below your level"
    return "Good fit"


# ---------- Putting the two sides together ----------

def is_teaser(job):
    """True for listings with almost no description, which resale sites post to get you to sign up."""
    return not has_requirements_list(job) and len(job["description"].split()) < MIN_WORDS


def says_enough(job, skills):
    """False when a score would rest on a teaser, or on just one or two skills."""
    return not is_teaser(job) and len(skills) >= MIN_SKILLS


def match_job(job, my_skills, my_years):
    """Compare one job with your skills. Returns a dictionary the screen can show."""
    must_haves, nice_to_haves = job_skills(job)
    have_must = must_haves & my_skills
    have_nice = nice_to_haves & my_skills

    points_possible = 2 * len(must_haves) + len(nice_to_haves)
    points_earned = 2 * len(have_must) + len(have_nice)
    score = None
    if says_enough(job, must_haves | nice_to_haves):
        score = round(100 * points_earned / points_possible)

    asked = years_asked(job)
    return {
        "score": score,  # None means the posting says too little to judge
        "have": sorted(have_must | have_nice),
        "missing_must": sorted(must_haves - my_skills),
        "missing_nice": sorted(nice_to_haves - my_skills),
        "years_asked": asked,
        "years_ok": asked is None or asked <= my_years + 1,
        "level": level_check(job["title"]),
    }
