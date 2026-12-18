"""Propose Keeping entries from what you actually did in Claude Code. Uploads nothing.

Usage:
  python timesheet.py                              this week, Monday up to today
  python timesheet.py --from 2026-12-14 --to 2026-12-18

Writes proposals/<from>_<to>.json (upload with: python script.py --input <file>)
and proposals/<from>_<to>.md, the reasoning behind every hour.
"""

import argparse
import datetime as dt
import glob
import json
import os
import sys
import time
from collections import defaultdict

import requests
from dotenv import dotenv_values, load_dotenv

import activity
import allocation
import mapping
from script import TASKS_FILE, KeepingClient, load_json

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
RULES_FILE = os.path.join(SCRIPT_DIR, "rules.json")
PROPOSALS_DIR = os.path.join(SCRIPT_DIR, "proposals")
TRANSCRIPTS_ROOT = os.path.expanduser("~/.claude/projects")
KEEPING_FIELD = "customfield_10281"
# Less than this over the whole period is a passing mention, not work.
MIN_TICKET_MINUTES = 5


def workdays(start, end):
    day = start
    while day <= end:
        if day.weekday() < 5:
            yield day
        day += dt.timedelta(days=1)


# ---------- sources ----------

def load_sessions(start, end, rules):
    """Work sessions between start and end (inclusive), as lists of activity.Event."""
    prefixes = set(rules["jira_prefixes"])
    sessions = []
    for path in glob.glob(os.path.join(TRANSCRIPTS_ROOT, "*", "*.jsonl")):
        folder = os.path.basename(os.path.dirname(path))
        if any(p in folder for p in rules["personal_dir_patterns"]):
            continue
        if dt.date.fromtimestamp(os.path.getmtime(path)) < start:
            continue
        with open(path, encoding="utf-8", errors="ignore") as f:
            events = [e for e in activity.session_events(f, prefixes) if start <= e.ts.date() <= end]
        if not events:
            continue
        is_work_folder = any(p in folder for p in rules["work_dir_patterns"])
        # Desktop-app chats live in scratch folders and mix work with private questions:
        # count them only when they mention a ticket.
        if is_work_folder or any(e.keys for e in events):
            sessions.append(events)
    return sessions


class Jira:
    def __init__(self, rules):
        env = dotenv_values(rules["jira_env_file"]) if os.path.exists(rules["jira_env_file"]) else {}
        self._auth = (env.get("ATLASSIAN_EMAIL"), env.get("ATLASSIAN_API_TOKEN"))
        self._url = rules["jira_url"]
        self.available = all(self._auth)
        self.issues = {}

    def lookup(self, key):
        """{'summary', 'keeping', 'parent'} for key and its ancestors, cached."""
        while key and key not in self.issues and self.available:
            response = requests.get(
                f"{self._url}/rest/api/3/issue/{key}",
                params={"fields": f"summary,parent,{KEEPING_FIELD}"},
                auth=self._auth,
                timeout=30,
            )
            if response.status_code != 200:
                self.issues[key] = {"summary": f"(Jira {response.status_code})", "keeping": None, "parent": None}
                break
            fields = response.json()["fields"]
            self.issues[key] = {
                "summary": fields.get("summary", ""),
                "keeping": (fields.get(KEEPING_FIELD) or {}).get("value"),
                "parent": (fields.get("parent") or {}).get("key"),
            }
            key = self.issues[key]["parent"]
        return self.issues.get(key, {})


def keeping_entries(client, days):
    entries = []
    for day in days:
        entries += client.entries_on(day.isoformat())
        time.sleep(0.15)
    return entries


# ---------- proposal ----------

def propose(start, end, rules, client, jira, matrix, ignore_existing=False):
    prefixes = set(rules["jira_prefixes"])
    days = list(workdays(start, end))
    raw = activity.active_minutes(load_sessions(start, end, rules), [(r["pattern"], r["ticket"]) for r in rules["keyword_rules"]])
    minutes = activity.drop_passing_mentions(activity.drop_excluded(raw, rules.get("excluded_tickets", [])), MIN_TICKET_MINUTES)

    history_start = start - dt.timedelta(weeks=rules["history_weeks"])
    history = mapping.history_from_entries(keeping_entries(client, workdays(history_start, start - dt.timedelta(days=1))), prefixes)
    current = [] if ignore_existing else keeping_entries(client, days)
    existing = defaultdict(float)
    for entry in current:
        existing[dt.date.fromisoformat(entry["date"])] += entry["hours"]

    tickets = {t for day in minutes.values() for t in day if t != activity.UNATTRIBUTED}
    for ticket in sorted(tickets | set(history)):
        jira.lookup(ticket)
    overrides = rules["overrides"]
    default_tasks = {int(k): v for k, v in rules["default_tasks"].items()}
    resolved = {t: mapping.resolve(t, jira.issues, history, overrides, matrix, default_tasks) for t in tickets}

    per_day = {}
    for day in days:
        combos = defaultdict(lambda: defaultdict(float))
        for ticket, mins in minutes.get(day, {}).items():
            found = resolved.get(ticket)
            # Unmapped minutes are left out, so the mapped work of that day fills the 8 hours.
            if found:
                combos[found[:2]][ticket] += mins
        per_day[day] = combos
    holidays = set().union(*(allocation.dutch_holidays(y) for y in {start.year, end.year}))
    entries, notes = allocation.build_entries(per_day, dict(existing), holidays)
    return entries, notes, minutes, resolved, existing


def write_report(path, start, end, entries, notes, minutes, resolved, existing, jira, matrix):
    names = {(r["project_id"], r["task_id"]): f"{r['project_name'].rsplit(' - ', 1)[0]} / {r['task_name']}" for r in matrix}
    lines = [f"# Keeping proposal {start} – {end}", "", "Nothing uploaded. Hours are whole and fill each day to 8.", ""]
    for day in workdays(start, end):
        day_minutes = minutes.get(day, {})
        lines.append(f"## {day:%a %d %b} — {sum(day_minutes.values()) / 60:.1f}h active in Claude, {existing.get(day, 0):g}h already in Keeping")
        for ticket, mins in sorted(day_minutes.items(), key=lambda item: -item[1]):
            found = resolved.get(ticket)
            target = f"{names.get(found[:2], found[:2])} ({found[2]})" if found else "UNMAPPED — spread over the day"
            summary = jira.issues.get(ticket, {}).get("summary", "")
            lines.append(f"- {mins:5.0f} min  {ticket} {summary[:60]} → {target}")
        for entry in (e for e in entries if e["date"] == day.isoformat()):
            lines.append(f"  - **{entry['hours']}h {names.get((entry['project_id'], entry['task_id']), '?')}**")
        lines.append("")
    if notes:
        lines += ["## Needs your attention", *[f"- {n}" for n in notes], ""]
    unmapped = sorted(t for t, found in resolved.items() if not found)
    if unmapped:
        lines += ["## Tickets with no Keeping project (add to overrides in rules.json)", *[f"- {t} {jira.issues.get(t, {}).get('summary', '')}" for t in unmapped], ""]
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    return "\n".join(lines)


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    today = dt.date.today()
    parser = argparse.ArgumentParser(description="Propose Keeping entries from Claude Code activity.")
    parser.add_argument("--from", dest="start", type=dt.date.fromisoformat, default=today - dt.timedelta(days=today.weekday()))
    parser.add_argument("--to", dest="end", type=dt.date.fromisoformat, default=today)
    parser.add_argument("--ignore-existing", action="store_true", help="propose full days even if Keeping has entries (use with script.py --replace)")
    args = parser.parse_args()

    load_dotenv(os.path.join(SCRIPT_DIR, ".env"))
    client = KeepingClient(os.getenv("KEEPING_ORG_ID"), os.getenv("KEEPING_API_TOKEN"))
    with open(RULES_FILE, encoding="utf-8") as f:
        rules = json.load(f)
    matrix = load_json(TASKS_FILE, "tasks.json (run: python script.py --refresh-tasks)")
    jira = Jira(rules)
    if not jira.available:
        print("⚠ No Jira credentials found; mapping uses your earlier Keeping bookings only.")

    entries, notes, minutes, resolved, existing = propose(args.start, args.end, rules, client, jira, matrix, args.ignore_existing)
    os.makedirs(PROPOSALS_DIR, exist_ok=True)
    base = os.path.join(PROPOSALS_DIR, f"{args.start}_{args.end}")
    with open(base + ".json", "w", encoding="utf-8") as f:
        json.dump(entries, f, indent=2)
    print(write_report(base + ".md", args.start, args.end, entries, notes, minutes, resolved, existing, jira, matrix))
    print(f"\nProposal: {base}.json\nCheck it:  python script.py --input \"{base}.json\" --dry-run")


if __name__ == "__main__":
    main()
