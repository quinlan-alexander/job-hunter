# Job Hunter

Find data jobs near you, see exactly what each one asks for, and see how well each one matches
your resume and which certifications would help. A later step adds a tailored resume per job.

## Step 1: search by location

- Type a location, a radius, and the job titles you want
- See live postings from LinkedIn, Indeed, Glassdoor, ZipRecruiter and company career sites
  (through the JSearch API, which reads Google for Jobs)
- Click any row to see its qualifications, must-have tools, and years of experience asked for
- Everything is saved to `jobs.db` on your computer, and repeat searches within 12 hours cost nothing
- **Title sets** in the sidebar fill in the titles box for you (edit them in `job_titles.py`)

## Step 2: match scores against your skills

- Scores use the skills in `master_resume.md`. Without that file, the app reads your Word resume instead.
- A posting under 100 words, or naming fewer than 3 known skills, gets no score: it says too little to judge.
- Put your resume (.docx) in this folder. The app always uses the newest .docx here and copies
  its layout for tailored resumes.
- Every job gets a **Match %**: the share of the job's skills that you have, with
  must-haves counting double and nice-to-haves counting once.
- **Level** flags titles above you (Senior/Lead Data Engineer = Reach) or below you (Junior, Intern).
- **Yrs asked** shows the experience the posting asks for, next to your own years.
- Click a job to see which skills you have, which must-haves you're missing, and which nice-to-haves you're missing.
- The skills it looks for are listed in `skills.py`. Add a line there to track a new skill.

## Step 3: cert check

- In the sidebar, pick a cert under **"What if I had this cert?"**
- The app adds that cert's skills to your resume's skills and re-scores every job. The table gains
  **With cert** and **Gain** columns, plus **Names cert** for postings that mention it by name.
- The box above the table shows which new skills the cert adds and how many jobs it would push past a 70% match.
- **Compare all certs on these jobs** (under the table) ranks every cert at once on the jobs you're looking at.
- The certs and the skills each one proves are listed in `certs.py`. Add or change entries there.
- A cert only "adds" skills you don't list yet, so a cert covering what you already do won't move your scores.

---

## Step 5: jobs on employers' own sites

- Each search also checks a free daily index of about a million jobs taken from employers' own hiring systems,
  then reads the full posting from the employer. It uses none of your monthly requests.
- It finds every data engineer, analyst and developer title within your radius, not just the titles you typed.
  Few jobs are new each week, so try **Posted within: Last 30 days**.
- The "Full-time only" setting doesn't apply here, because the index doesn't say.
- iCIMS postings, and Workday jobs open in several places, are missed because the index has no city for them.
- Listings with almost no description are hidden. Uncheck the box in the sidebar to see them.
- The index comes from [Job Board Aggregator](https://github.com/Riley-Dorrington/job-board-aggregator), whose data is
  free for non-commercial use (CC BY-NC 4.0).

## Step 4: tailored resumes and the review screen

- The app opens on your saved jobs. Pick one to read or download its tailored resume, then mark it
  **Applied** or **Skipped**. Marking it Applied records the date and the exact resume you sent.
- **Show** follows a job through the steps: To review, Drafts, Ready to apply, Applied (or Skipped).
- Jobs show as cards that fit a phone. **Sort and layout** switches to the table, and shows long shots
  (below a 50% match, or titles above your level), which are hidden at first.
- Pay comes from the listing, or from the description when the listing leaves it out.
- A job is matched to its resume by file name, so keep the names in the `tailored` folder as they are.
  Downloads get a name for employers instead: `Your_Name_Resume_Company.docx`.
- `master_resume.md` holds your confirmed facts and approved bullets. It's the only source the AI may use.
- `python tailor.py` lists your best saved jobs. `python tailor.py 3` drafts a resume for job 3.
- Every number, tool and job title is checked against your facts. A draft that fails twice is rejected.
- Finished Word files go in the `tailored` folder. Read each one before you send it: the checks can't
  catch every exaggeration.
- Asking Claude Code to write a resume needs no API key. Running `tailor.py` yourself uses the paid Claude API: put `ANTHROPIC_API_KEY` in `.env` (see `.env.example`).
- Your name and contact details are never sent.

## Tailor my resume

- In a job, **Tailor my resume** saves a request. Your computer checks for requests every 15 minutes while you're
  signed in and it's awake, writes up to 3, and puts each draft in the app. To write them right away, double-click
  `write_resumes.bat`.
- Read each draft, then **Approve** or **Discard** it. It becomes a Word file in your resumes only once approved.
- It uses Claude Code and counts toward your Claude plan's limits, not the paid API. At the limit, requests wait.
  Keep extra paid usage turned off in your Claude settings so going over can't cost money.
- `schedule_writer.ps1` sets up the 15-minute check, and says how to remove it. `writer.log` shows what happened.
- If Claude Code gets signed out, requests fail with a message. Open Claude Code, run `/login`, and ask again.

## Morning search

- `python morning.py` runs the day's title sets (see `job_titles.py`) for Los Angeles, 25 miles, plus employers' sites.
  `python morning.py --dry-run` shows what it would search without using any requests.
- It looks back to each title's last search, so a skipped morning is caught up the next time.
- Once the code is on GitHub, `.github/workflows/morning-search.yml` runs it on weekdays, starting at 6:17 a.m.
  because GitHub can run late. It needs two repository secrets: `DATABASE_URL` and `JSEARCH_API_KEY`.
- Jobs found in the last 24 hours are marked **New today**.

## Online database (optional)

- With `DATABASE_URL` in `.env`, the app uses that Postgres database instead of `jobs.db`. Remove the line to go back.
- `python cloud.py --with-jobs` copies everything the first time. After that, `python cloud.py` sends new resumes.
  Both list what will be sent and wait for a yes.
- To run the Postgres tests, set `TEST_DATABASE_URL` to an empty database **on this computer**. They erase it.

## One-time setup (about 10 minutes)

### 1. Get a free API key

1. Go to https://openwebninja.com/api/jsearch and sign up.
2. Choose the **free plan** (200 requests a month).
3. Copy your API key from your dashboard.

### 2. Install

Open a terminal **inside this folder**.
(Windows shortcut: open the folder in File Explorer, click the address bar, type `cmd`, press Enter.)

**Windows**
```
python -m venv .venv
.venv\Scripts\activate
python -m pip install -r requirements.txt
```

**Mac**
```
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
```

The first line creates a private Python environment for this app (the `.venv` folder),
the second turns it on, and the third installs the libraries the app uses.

### 3. Add your key

Make a copy of `.env.example` named `.env`:

- Windows: `copy .env.example .env`
- Mac: `cp .env.example .env`

Open `.env` in any text editor, paste your key after `JSEARCH_API_KEY=` (no spaces, no quotes), and save.

### 4. Run it

```
streamlit run app.py
```

Your browser opens at http://localhost:8501. To stop the app, press `Ctrl+C` in the terminal.

**Every time after this:** open a terminal in this folder, run the "turn it on" line from step 2
(`.venv\Scripts\activate` or `source .venv/bin/activate`), then `streamlit run app.py`.

---

## Making 200 free requests last

- Each job title you search costs 1 request and returns up to 10 jobs.
- Two titles searched once a day is about 60 requests a month.
- Leave **"Reuse searches from the last 12 hours"** checked. Uncheck it only when you want fresh results.
- The sidebar shows how many requests the app has used this month.

## What's in this folder

| File | What it does |
|---|---|
| `app.py` | The screen you see (Streamlit) |
| `jobs_api.py` | Calls JSearch and cleans each job into simple fields |
| `database.py` | Saves searches, jobs and statuses to `jobs.db`, or to an online Postgres database when `DATABASE_URL` is set |
| `search.py` | Runs a search and saves the results, for both the screen and the morning search |
| `morning.py` | The weekday morning search |
| `cloud.py` | Sends your resumes and saved jobs to the online database |
| `matching.py` | Step 2: reads your skills and scores each job against them |
| `skills.py` | The list of skills (and their spellings) the app looks for |
| `job_titles.py` | The title sets in the sidebar |
| `cert_check.py` | Step 3: re-scores jobs as if you had a cert |
| `certs.py` | The list of certs and the skills each one proves |
| `employer_jobs.py` | Step 5: finds jobs on employers' own sites |
| `tailor.py` | Step 4: drafts a resume for a job and checks it against your facts |
| `resume_requests.py` | Tracks each resume you ask for, from request to approval |
| `writer.py` | Writes the requested resumes on your computer, using your Claude plan |
| `write_resumes.bat` | Double-click to write waiting resumes now |
| `schedule_writer.ps1` | Sets up the 15-minute check in Windows |
| `resume_facts.py` | Reads `master_resume.md` |
| `resume_docx.py` | Puts a draft into a copy of your Word resume |
| `master_resume.md` | Your confirmed facts and approved bullets (private) |
| `tests/` | Offline tests with a fake API response, so they use no requests. Run: `python -m unittest discover tests` |
| `.env` | Your API key. Never share it or upload it (`.gitignore` already keeps it off GitHub) |

## If something goes wrong

- **"No API key found"**: the `.env` file is missing, misnamed (watch for `.env.txt`), or the key isn't pasted in.
- **"The API key was rejected"**: re-copy the key from your OpenWeb Ninja dashboard.
- **"You've hit the API's request limit"**: the free plan's monthly requests are used up. Saved searches still work.
- **A job shows no qualifications**: that posting didn't list them separately. Open "Full job description".
- **"Put your resume in the job-hunter folder"**: copy your resume .docx next to `app.py`, then refresh the page.
- **A skill you have shows as missing**: either it isn't in `master_resume.md`, or `skills.py` doesn't know that spelling yet.
- **"The job API took too long to answer"**: the app already waited 90 seconds and tried twice. Wait a few minutes and search again.

## Coming next

- **Private hosting**, so the app opens on your phone and the morning search runs by itself
- **Later:** San Francisco, cover letters, and GitHub polish
