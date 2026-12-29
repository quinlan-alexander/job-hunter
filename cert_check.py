"""
cert_check.py: Step 3. Shows which jobs a certification would help with.

The idea is a simple "what if": add the cert's skills to the skills on your resume,
re-score every job with the same match_job() from step 2, and compare before and after.
"""

import re

import matching
from certs import CERTS, GOOD_MATCH


def job_text(job):
    """Everything a posting says, in one string, for finding cert names."""
    parts = [job["description"]] + job["qualifications"] + job["required_tech"] + job["preferred_tech"]
    return "\n".join(parts)


def mentions_cert(job, cert_name):
    """True if the posting names this certification."""
    text = job_text(job)
    return any(re.search(pattern, text, re.IGNORECASE) for pattern in CERTS[cert_name]["names"])


def skills_with_cert(my_skills, cert_name):
    return my_skills | set(CERTS[cert_name]["skills"])


def score_with_cert(job, my_skills, my_years, cert_name):
    """The job's match score if you also had this cert."""
    return matching.match_job(job, skills_with_cert(my_skills, cert_name), my_years)["score"]


def gain(before, after):
    """How many points the cert adds. None when the job has no score."""
    if before is None or after is None:
        return None
    return after - before


def compare_certs(jobs, my_skills, my_years):
    """One summary row per cert across all the jobs on screen, best first.

    'Pushes past 70%' counts jobs that are below a strong match today and would be at or above it with the cert.
    """
    rows = []
    for cert_name, cert in CERTS.items():
        gains = []
        pushed_past = 0
        for job in jobs:
            before = matching.match_job(job, my_skills, my_years)["score"]
            after = score_with_cert(job, my_skills, my_years, cert_name)
            if gain(before, after) is not None:
                gains.append(after - before)
                if before < GOOD_MATCH <= after:
                    pushed_past += 1
        rows.append({
            "Cert": cert_name,
            "New skills for you": ", ".join(sorted(set(cert["skills"]) - my_skills)) or "none (you have them all)",
            "Jobs naming it": sum(mentions_cert(job, cert_name) for job in jobs),
            "Avg match gain": round(sum(gains) / len(gains), 1) if gains else 0.0,
            f"Pushed past {GOOD_MATCH}%": pushed_past,
        })
    rows.sort(key=lambda row: (row[f"Pushed past {GOOD_MATCH}%"], row["Avg match gain"]), reverse=True)
    return rows
