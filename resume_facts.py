"""
resume_facts.py: Step 4. Reads master_resume.md, the only source of facts for tailored resumes.

Why a separate file of facts? The AI can only reword what is written there, and the checks in
tailor.py compare every draft against it. To add a fact or bullet, edit master_resume.md.
"""

import re
from pathlib import Path

MASTER_PATH = Path(__file__).parent / "master_resume.md"

# Start of a "## " heading in master_resume.md -> words that identify the same job in the Word resume
JOBS = {"LAUSD": "Los Angeles Unified", "Estes": "Estes Express"}

# Text under these labels may be used. Anything else (like "Don't claim") never counts as a fact.
USABLE_LABELS = ("Facts", "Approved bullets")


def read_items(text):
    """Yield (section, project, label, item) for every "- " line, joining wrapped lines."""
    section = project = label = ""
    item = None
    for line in text.splitlines() + [""]:
        if item is not None and line.startswith("  "):
            item += " " + line.strip()
            continue
        if item is not None:
            yield section, project, label, item
            item = None
        if line.startswith("## "):
            section, project, label = line[3:], "", ""
        elif line.startswith("### "):
            project, label = line[4:], ""
        elif line.startswith("- "):
            item = line[2:].strip()
        elif line.strip():
            label = line.strip()


def load(path=None):
    """Return the summary, the skills, the approved bullets, and the whole file as text."""
    text = Path(path or MASTER_PATH).read_text(encoding="utf-8")
    summary, skills, bullets, usable = "", [], [], {}

    for section, project, label, item in read_items(text):
        if section == "Summary":
            summary = item
        elif section == "Skills" and item.startswith("Strong:"):
            # Split on commas, except the ones inside parentheses
            skills = [s.strip() for s in re.split(r",\s*(?![^(]*\))", item.removeprefix("Strong:"))]
        else:
            job = next((name for name in JOBS if section.startswith(name)), None)
            if job and label in USABLE_LABELS:
                usable.setdefault((job, project), []).append(item)
                if label == "Approved bullets":
                    bullets.append({"id": len(bullets) + 1, "job": job, "project": project, "text": item})

    for bullet in bullets:
        bullet["facts"] = "\n".join(usable[(bullet["job"], bullet["project"])])
    return {"summary": summary, "skills": skills, "bullets": bullets, "text": text}
