"""
writer.py: writes the resumes you asked for in the app, using Claude Code on this computer.

    python writer.py      writes up to 3 waiting resumes (or double-click write_resumes.bat)

Windows runs it every 15 minutes (see schedule_writer.ps1). It uses your Claude plan, never the paid API:
API keys are removed before Claude starts, and it stops unless Claude Code is signed in with your plan.
Your name and contact details are never sent. Claude gets no tools, so a posting can't make it do anything.
"""

import io
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from pydantic import ValidationError

import database
import matching
import resume_docx
import resume_facts
import resume_requests
import tailor

MOST_PER_RUN = 3
MODEL = "sonnet"
TIME_LIMIT = 600  # seconds for one draft
LOG_PATH = matching.APP_FOLDER / "writer.log"
LIMIT_MESSAGE = "Your Claude plan's limit was reached. This will try again by itself."
LIMIT_WORDS = re.compile(r"\blimit\b|rate_limit", re.IGNORECASE)

log = logging.getLogger("writer")


class LimitReached(Exception):
    """The plan's usage limit is used up for now."""


def plan_only_environment():
    """This computer's settings without anything that could switch Claude Code to paid API use."""
    return {name: value for name, value in os.environ.items()
            if not name.upper().startswith(("ANTHROPIC_", "CLAUDE")) or name.upper() == "CLAUDE_CONFIG_DIR"}


def run_claude(*arguments, text=""):
    program = shutil.which("claude") or str(Path.home() / ".local/bin/claude.exe")
    try:
        # A temporary folder, so Claude Code doesn't pick up files from this project
        return subprocess.run([program, *arguments], input=text, capture_output=True, text=True, encoding="utf-8",
                              env=plan_only_environment(), cwd=tempfile.gettempdir(), timeout=TIME_LIMIT,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    except FileNotFoundError as error:
        raise tailor.TailorError("Claude Code wasn't found on your computer.") from error
    except subprocess.TimeoutExpired as error:
        raise tailor.TailorError("Claude took too long. Try again.") from error


def read_json(text):
    try:
        found = json.loads(text)
    except ValueError:
        found = None
    return found if isinstance(found, dict) else {}


def signed_in_with_plan():
    status = read_json(run_claude("auth", "status"))
    return bool(status.get("loggedIn")) and status.get("authMethod") == "claude.ai"


def ask_plan(message):
    """One request to Claude Code. Returns (draft, cost), and the cost is always 0."""
    reply = read_json(run_claude(
        "-p", "--model", MODEL, "--effort", "medium", "--output-format", "json",
        "--tools", "", "--safe-mode", "--strict-mcp-config", "--no-session-persistence",
        "--json-schema", json.dumps(tailor.TailoredResume.model_json_schema()),
        "--system-prompt", tailor.instructions(),
        text=message))
    if reply.get("is_error") or not reply.get("structured_output"):
        reason = str(reply.get("result") or "no answer")
        if reply.get("api_error_status") == 429 or (reply.get("is_error") and LIMIT_WORDS.search(reason)):
            raise LimitReached(reason)
        raise tailor.TailorError(f"Claude couldn't finish this one ({reason[:200]}). Try again.")
    try:
        return tailor.TailoredResume.model_validate(reply["structured_output"]), 0
    except ValidationError as error:
        raise tailor.TailorError("Claude's answer was garbled. Try again.") from error


def write_one(request, job, master):
    """Draft, fact-check and save one resume."""
    previous = resume_requests.previous_draft(job["job_id"])

    def ask(job, master, problems=()):
        return ask_plan(tailor.build_message(job, master, problems, request["note"], previous))

    result = tailor.tailor_resume(job, master, ask=ask)
    if result["problems"]:
        return resume_requests.finish(request["request_id"], "Failed", problem="It didn't pass the fact check: "
                                      + "; ".join(result["problems"]))
    word_file = io.BytesIO()
    resume_docx.build(result, master).save(word_file)
    originals = {bullet["id"]: bullet["text"] for bullet in master["bullets"]}
    draft = {"summary": result["summary"], "was_summary": master["summary"], "skills": result["skills"],
             "bullets": [{**bullet, "was": originals[bullet["id"]]} for bullet in result["bullets"]]}
    resume_requests.finish(request["request_id"], "Draft", draft, word_file.getvalue())


def write_waiting():
    """Write what's waiting, oldest first. Returns how many requests were handled."""
    resume_requests.restart_stuck()
    done = 0
    while done < MOST_PER_RUN and (request := resume_requests.claim_next()):
        number = request["request_id"]
        try:
            if done == 0 and not signed_in_with_plan():
                raise tailor.TailorError("Claude Code isn't signed in with your Claude plan on your computer. "
                                         "Open it, run /login, then ask again.")
            job = next((job for job in database.all_jobs() if job["job_id"] == request["job_id"]), None)
            if job is None:
                raise tailor.TailorError("This job is no longer saved.")
            write_one(request, job, resume_facts.load())
            log.info("Request %s handled", number)
        except LimitReached as error:
            resume_requests.finish(number, "Waiting", problem=LIMIT_MESSAGE)
            log.warning("Stopped at the plan's limit: %s", error)
            break
        except Exception as error:  # one bad request shouldn't leave it stuck or block the others
            shown = str(error) if isinstance(error, (tailor.TailorError, ValueError)) else "Something went wrong."
            resume_requests.finish(number, "Failed", problem=shown)
            log.exception("Request %s failed", number)
        done += 1
    return done


def main():
    from dotenv import load_dotenv
    # The schedule runs this without a window, so what happened goes to a file
    handlers = [logging.FileHandler(LOG_PATH, encoding="utf-8")] + ([logging.StreamHandler()] if sys.stdout else [])
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(message)s", handlers=handlers)
    log.setLevel(logging.INFO)
    load_dotenv(matching.APP_FOLDER / ".env")
    try:
        database.create_tables()
        done = write_waiting()
    except (database.ConnectionProblem, database.psycopg.Error) as error:
        log.error("Couldn't use the online database: %s", type(error).__name__)
        sys.exit(1)
    if sys.stdout:
        print(f"{done} handled. Check the app." if done else "No resumes are waiting.")


if __name__ == "__main__":
    main()
