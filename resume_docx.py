"""
resume_docx.py: Step 4. Puts a tailored draft into a copy of your Word resume.

It changes only the summary, the two skills lines and the bullets, and keeps their formatting.
Everything else (name, contact details, employers, titles, dates, education) is copied as it is.
Finished files go in the tailored folder, so the app never mistakes one for your main resume.
"""

import copy
import re
import unicodedata
from datetime import date

from docx import Document

import matching
from resume_facts import JOBS

OUTPUT_FOLDER = matching.APP_FOLDER / "tailored"
LANGUAGES = ("Python", "SQL", "R")  # these go on the "Languages:" line, the rest on "Data & BI:"


def is_bullet(paragraph):
    properties = paragraph._p.pPr
    return properties is not None and properties.numPr is not None


def set_text(paragraph, text, run_index=0):
    """Replace a paragraph's text from one run onward, keeping that run's font."""
    paragraph.runs[run_index].text = text
    for extra in paragraph.runs[run_index + 1:]:
        extra._r.getparent().remove(extra._r)


def find_parts(document):
    """Locate the parts that may change. Stops with a clear message if the layout is different."""
    parts = {"bullets": {job: [] for job in JOBS}}
    current_job = None
    previous = None
    for paragraph in document.paragraphs:
        text = paragraph.text.strip()
        if not text:
            continue
        if text == "SKILLS":
            parts["summary"] = previous
        elif text.startswith("Languages:"):
            parts["languages"] = paragraph
        elif text.startswith("Data & BI:"):
            parts["data"] = paragraph
        elif is_bullet(paragraph):
            if current_job:
                parts["bullets"][current_job].append(paragraph)
        else:
            heading = next((job for job, words in JOBS.items() if words in text), None)
            if heading:
                current_job = heading
            elif text.isupper():
                current_job = None
        previous = paragraph

    missing = [name for name in ("summary", "languages", "data") if parts.get(name) is None]
    missing += [f"{job} bullets" for job, found in parts["bullets"].items() if not found]
    if missing:
        raise ValueError(f"Couldn't find these in your Word resume: {', '.join(missing)}")
    return parts


def fill_resume(document, result, master):
    parts = find_parts(document)
    job_of = {bullet["id"]: bullet["job"] for bullet in master["bullets"]}

    set_text(parts["summary"], result["summary"])
    languages = [s for s in result["skills"] if s.split(" (")[0] in LANGUAGES]
    others = [s for s in result["skills"] if s not in languages]
    set_text(parts["languages"], ", ".join(languages), run_index=1)  # run 0 is the bold label
    set_text(parts["data"], ", ".join(others), run_index=1)

    for job, paragraphs in parts["bullets"].items():
        texts = [bullet["text"] for bullet in result["bullets"] if job_of[bullet["id"]] == job]
        while len(paragraphs) < len(texts):
            clone = copy.deepcopy(paragraphs[-1]._p)
            paragraphs[-1]._p.addnext(clone)
            paragraphs.append(type(paragraphs[-1])(clone, paragraphs[-1]._parent))
        for paragraph, text in zip(paragraphs, texts):
            set_text(paragraph, text)
        for unused in paragraphs[len(texts):]:
            unused._p.getparent().remove(unused._p)


def file_label(job):
    """The part of a resume's file name that says which job it's for."""
    return re.sub(r"[^A-Za-z0-9]+", "_", f"{job['company']}_{job['title']}").strip("_")[:80]


def download_name(path, job):
    """What an employer sees, like Your_Name_Resume_Company.docx. The saved file keeps its own name,
    because that's how the app matches it to its job."""
    your_name = next((p.text for p in Document(path).paragraphs if p.text.strip()), "")  # a resume's first line
    company = re.sub(r"\(.*?\)", "", job["company"])
    company = re.sub(r"[,\s]+(inc|llc|ltd|corp|corporation)\.?\s*$", "", company, flags=re.IGNORECASE)
    plain = unicodedata.normalize("NFKD", f"{your_name} Resume {company}").encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Za-z0-9]+", "_", plain).strip("_")[:80].rstrip("_") + ".docx"


def resumes_for(job, folder=None):
    """Tailored resumes already written for a job, newest first."""
    pattern = re.compile(r"\d{8}_" + re.escape(file_label(job)) + r"(_\d+)?\.docx")
    files = [path for path in (folder or OUTPUT_FOLDER).glob("*.docx") if pattern.fullmatch(path.name)]
    return sorted(files, key=lambda path: path.stat().st_mtime, reverse=True)


def new_path(job, folder=None):
    """A file name for this job's next resume that isn't taken yet."""
    folder = folder or OUTPUT_FOLDER
    name = file_label(job)
    path = folder / f"{date.today():%Y%m%d}_{name}.docx"
    copy_number = 2
    while path.exists():
        path = folder / f"{date.today():%Y%m%d}_{name}_{copy_number}.docx"
        copy_number += 1
    return path


def build(result, master):
    """The finished resume as a Word document that isn't saved anywhere yet."""
    if result["problems"]:
        raise ValueError("This draft failed the fact checks, so it can't be saved.")
    template = matching.find_resume_file()
    if template is None:
        raise ValueError("Put your resume (.docx) in the job-hunter folder first.")
    document = Document(template)
    fill_resume(document, result, master)
    return document


def save_resume(result, master, job, folder=None):
    """Save the finished resume and return its path. Never overwrites an earlier one."""
    document = build(result, master)
    path = new_path(job, folder)
    path.parent.mkdir(exist_ok=True)
    document.save(path)
    return path
