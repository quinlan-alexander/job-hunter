"""
job_titles.py: ready-made sets of job titles for the search box.

Pick a set in the sidebar (it fills in the titles box), then edit the box if you want.
Each title costs 1 request, so the set names say how often to run them.
The morning search (morning.py) follows that schedule and uses about 120 of your 200 free requests a month.
Change these lists any time; the app picks up your edits the next time it reruns.
"""

TITLE_SETS = {
    "Daily: core data engineering": "data engineer, analytics engineer",
    "Mon/Wed/Fri: pipelines and BI": "ETL developer, BI engineer, SQL developer",
    "Tue/Thu: integration and analyst step-up": "data integration engineer, power bi developer, senior data analyst",
    "Weekly: public sector and education": "data systems analyst, information systems analyst",
}

# Which sets the morning search runs each day. Monday is 0; the weekly set runs on Tuesdays.
CORE, PIPELINES, INTEGRATION, PUBLIC_SECTOR = TITLE_SETS
MORNING_SETS = {
    0: [CORE, PIPELINES],
    1: [CORE, INTEGRATION, PUBLIC_SECTOR],
    2: [CORE, PIPELINES],
    3: [CORE, INTEGRATION],
    4: [CORE, PIPELINES],
}
