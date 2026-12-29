# Plan: Job Hunter, Step 4 (tailored resumes)

Goal: see new, relevant LA jobs each weekday morning and send about 5 well-matched
applications a day, each with a truthful resume tailored to the posting.

## Daily flow
1. Before 7 a.m. on weekdays, GitHub Actions searches LA (25 miles) for the title sets
   in `job_titles.py`. It catches up if a morning is skipped. Mondays cover the weekend.
2. The app shows only new jobs, best match first. Jobs below a 50% match or marked "Reach"
   are hidden behind a switch.
3. **Tailor resume** drafts a version from the master file.
4. Review the changes side by side, plus missing skills, then edit, approve, or reject.
5. The app saves a Word file in the current resume's format. The user applies through the link
   and marks the job Applied.

## Decisions
- Extend this app; don't start over.
- Resume model: Claude Sonnet 5.6 (`claude-sonnet-5-6`), as a one-line setting. Compare it with
  Opus 5.6 on the same 3 jobs before settling.
- The AI may change only the summary, the skills order, and which bullets appear and how they're worded.
- Locked, and checked by code: employers, job titles, dates, degrees, numbers.
- Missing skills are listed for the user, never added to the resume.
- Name and contact details are never sent to the AI.
- The app shows its monthly AI cost.
- Job statuses: New, Tailored, Applied, Skipped. Keep the exact resume sent for each job.
- The user submits every application; the app never auto-applies.
- Stay within 200 JSearch requests a month (weekday searches use about 118).
- Hosting: Streamlit Community Cloud (private app), Neon Postgres for data, GitHub for code only.

## Build order
| # | Step | Done when |
|---|---|---|
| 1 | Rebuild `.venv` | App opens and all tests pass |
| 2 | Interview the user for the master file | User confirms every fact |
| 3 | Tailoring, fact checks, Word export | 3 real jobs give resumes the user would send |
| 4 | Review screen and job statuses | A job can go from New to Applied in the app |
| 5 | Morning search | Runs on its own for 3 weekdays |

## Later
San Francisco as its own separate list, cover letters, GitHub.
