"""Upload time entries from input.json to Keeping, after validating them.

Usage:
  python script.py                  validate input.json, show a summary, ask, then upload
  python script.py --dry-run        validate and show the summary only
  python script.py --input FILE     use FILE instead of input.json (e.g. a proposal from timesheet.py)
  python script.py --refresh-tasks  rebuild tasks.json and rovo_matrix.txt from Keeping
"""

import argparse
import datetime
import json
import os
import sys
import time
from collections import defaultdict

import requests
from dotenv import load_dotenv

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
INPUT_FILE = os.path.join(SCRIPT_DIR, "input.json")
TASKS_FILE = os.path.join(SCRIPT_DIR, "tasks.json")
PROMPT_MATRIX_FILE = os.path.join(SCRIPT_DIR, "rovo_matrix.txt")
API_ROOT = "https://api.keeping.nl/v1"
REQUIRED_FIELDS = ("project_id", "task_id", "date", "hours")
HOURS_PER_DAY = 8
HOURS_PER_WEEK = 40
# Keeping's rate limit; also keeps the run readable.
REQUEST_DELAY_SECONDS = 0.5


# ---------- pure logic (tested in test_script.py) ----------

def validate_entries(entries, matrix):
    """Return (errors, warnings). Errors block the upload, warnings only need a look."""
    known = {(row["project_id"], row["task_id"]) for row in matrix}
    errors, warnings = [], []
    hours_per_day = defaultdict(float)

    for idx, item in enumerate(entries, start=1):
        missing = [field for field in REQUIRED_FIELDS if field not in item]
        if missing:
            errors.append(f"entry {idx}: missing {', '.join(missing)}")
            continue
        try:
            datetime.date.fromisoformat(item["date"])
        except (TypeError, ValueError):
            errors.append(f"entry {idx}: date '{item['date']}' is not YYYY-MM-DD")
            continue
        if not isinstance(item["hours"], (int, float)) or item["hours"] <= 0:
            errors.append(f"entry {idx}: hours must be a positive number, got {item['hours']!r}")
            continue
        if (item["project_id"], item["task_id"]) not in known:
            errors.append(
                f"entry {idx}: project/task {item['project_id']}/{item['task_id']} is not in tasks.json"
                " (run --refresh-tasks if it is new)"
            )
            continue
        hours_per_day[item["date"]] += item["hours"]

    hours_per_week = defaultdict(float)
    for day, hours in sorted(hours_per_day.items()):
        date = datetime.date.fromisoformat(day)
        if date.weekday() >= 5:
            warnings.append(f"{day} is a {date.strftime('%A')}")
        elif hours != HOURS_PER_DAY:
            warnings.append(f"{day} totals {hours:g}h, expected {HOURS_PER_DAY}h")
        year, week, _ = date.isocalendar()
        hours_per_week[f"{year}-W{week:02d}"] += hours

    for week, hours in sorted(hours_per_week.items()):
        if hours > HOURS_PER_WEEK:
            warnings.append(f"week {week} totals {hours:g}h, more than {HOURS_PER_WEEK}h")

    return errors, warnings


def split_already_booked(entries, existing_entries):
    """Split entries into (to_upload, skipped): skipped ones already have a Keeping entry
    on the same day for the same project and task, so a rerun never doubles hours."""
    booked = {(e["date"], e["project_id"], e["task_id"]) for e in existing_entries}
    to_upload, skipped = [], []
    for item in entries:
        key = (item["date"], item["project_id"], item["task_id"])
        (skipped if key in booked else to_upload).append(item)
    return to_upload, skipped


def build_matrix(projects, task_names):
    """One row per project/task combination the user can book on."""
    return [
        {
            "project_name": f"{project['name']} - {project['client']['name']}",
            "project_id": project["id"],
            "task_name": task_names[assignment["task_id"]],
            "task_id": assignment["task_id"],
        }
        for project in projects
        if project.get("state", "active") == "active"
        for assignment in project["task_assignments"]
    ]


def format_matrix_for_prompt(rows):
    """Compact text for the Rovo prompt: one line per project, its tasks after the name."""
    grouped = {}
    for row in rows:
        grouped.setdefault((row["project_id"], row["project_name"]), []).append(row)
    return "\n".join(
        f"{project_id} | {name} | " + "; ".join(f"{t['task_id']} {t['task_name']}" for t in tasks)
        for (project_id, name), tasks in grouped.items()
    )


# ---------- Keeping API ----------

class KeepingClient:
    def __init__(self, organisation_id, token):
        self._base = f"{API_ROOT}/{organisation_id}"
        self._session = requests.Session()
        self._session.headers.update(
            {
                "Accept": "application/json",
                "Content-Type": "application/json",
                "Authorization": f"Bearer {token}",
                "User-Agent": "KeepingTimeSync",
            }
        )

    def _get(self, path, **params):
        response = self._session.get(f"{self._base}/{path}", params=params, timeout=30)
        response.raise_for_status()
        return response.json()

    def projects(self):
        """Projects the user can book on; works without admin rights."""
        projects, page = [], 1
        while True:
            data = self._get("projects", per_page=100, page=page)
            projects.extend(data["projects"])
            if data["meta"]["current_page"] >= data["meta"]["last_page"]:
                return projects
            page += 1

    def task_name(self, task_id):
        # The task list needs admin rights; a single task does not.
        return self._get(f"tasks/{task_id}")["task"]["name"]

    def entries_on(self, date):
        return self._get("time-entries", date=date)["time_entries"]

    def create_entry(self, item):
        body = {field: item[field] for field in (*REQUIRED_FIELDS, "note") if field in item}
        body.setdefault("purpose", "work")
        return self._session.post(f"{self._base}/time-entries", json=body, timeout=30)


# ---------- commands ----------

def load_json(path, what):
    if not os.path.exists(path):
        sys.exit(f"❌ {what} not found: {path}")
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except json.JSONDecodeError as e:
        sys.exit(f"❌ {os.path.basename(path)} is not valid JSON: {e}")
    if not isinstance(data, list):
        sys.exit(f"❌ {os.path.basename(path)} must be a JSON array.")
    return data


def refresh_tasks(client):
    projects = client.projects()
    task_ids = sorted({a["task_id"] for p in projects for a in p["task_assignments"]})
    print(f"Found {len(projects)} projects with {len(task_ids)} distinct tasks; reading task names...")
    task_names = {}
    for task_id in task_ids:
        task_names[task_id] = client.task_name(task_id)
        time.sleep(0.2)
    rows = build_matrix(projects, task_names)
    with open(TASKS_FILE, "w", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False, indent=2)
    with open(PROMPT_MATRIX_FILE, "w", encoding="utf-8") as f:
        f.write(format_matrix_for_prompt(rows) + "\n")
    print(f"✓ Wrote {len(rows)} project/task combinations to tasks.json and rovo_matrix.txt")


def print_summary(entries, matrix):
    names = {(r["project_id"], r["task_id"]): f"{r['project_name']} / {r['task_name']}" for r in matrix}
    by_day = defaultdict(list)
    for item in entries:
        by_day[item["date"]].append(item)
    for day in sorted(by_day):
        total = sum(i["hours"] for i in by_day[day])
        print(f"\n{day} ({datetime.date.fromisoformat(day):%a}) — {total:g}h")
        for item in by_day[day]:
            label = names.get((item["project_id"], item["task_id"]), "?")
            print(f"  {item['hours']:>4g}h  {label}  [{item.get('note') or ''}]")


def upload(client, entries, dry_run):
    matrix = load_json(TASKS_FILE, "tasks.json (run --refresh-tasks first)")
    errors, warnings = validate_entries(entries, matrix)
    print_summary(entries, matrix)
    if errors:
        print("\n❌ Fix these before uploading:")
        print("\n".join(f"  - {e}" for e in errors))
        sys.exit(1)
    if warnings:
        print("\n⚠ Check these:")
        print("\n".join(f"  - {w}" for w in warnings))

    existing = [e for day in sorted({i["date"] for i in entries}) for e in client.entries_on(day)]
    to_upload, skipped = split_already_booked(entries, existing)
    for item in skipped:
        print(f"  ↷ already in Keeping, skipped: {item['date']} {item['project_id']}/{item['task_id']}")

    print(f"\n{len(to_upload)} entries to upload, {sum(i['hours'] for i in to_upload):g}h in total.")
    if dry_run or not to_upload:
        return
    if input("Upload them to Keeping? [y/N] ").strip().lower() != "y":
        print("Nothing uploaded.")
        return

    failed = 0
    for idx, item in enumerate(to_upload, start=1):
        response = client.create_entry(item)
        if response.status_code == 201:
            print(f"[{idx}/{len(to_upload)}] ✓ {item['date']} {item['hours']}h")
        else:
            failed += 1
            print(f"[{idx}/{len(to_upload)}] ✗ {item['date']} ({response.status_code}): {response.text}")
        time.sleep(REQUEST_DELAY_SECONDS)
    print(f"\nDone: {len(to_upload) - failed} uploaded, {failed} failed. Review them in Keeping.")


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Sync time entries to Keeping.")
    parser.add_argument("--dry-run", action="store_true", help="validate and summarise only")
    parser.add_argument("--refresh-tasks", action="store_true", help="rebuild tasks.json from Keeping")
    parser.add_argument("--input", default=INPUT_FILE, help="entries file to upload (default: input.json)")
    args = parser.parse_args()

    load_dotenv(os.path.join(SCRIPT_DIR, ".env"))
    organisation_id, token = os.getenv("KEEPING_ORG_ID"), os.getenv("KEEPING_API_TOKEN")
    if not organisation_id or not token:
        sys.exit("❌ Missing KEEPING_ORG_ID or KEEPING_API_TOKEN in the .env file.")
    client = KeepingClient(organisation_id, token)

    if args.refresh_tasks:
        refresh_tasks(client)
    else:
        upload(client, load_json(args.input, os.path.basename(args.input)), args.dry_run)


if __name__ == "__main__":
    main()
