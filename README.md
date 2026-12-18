# 🚀 Jira to Keeping Automated Time Sync

An automated pipeline that bridges Atlassian Jira (via Rovo AI) and Keeping to bulk-sync time entries in seconds.

---

## 📌 Architecture Overview

Atlassian Jira ──(1. Rovo Prompt)──> Rovo AI Assistant
                                        │
                                        │ (2. Generates mapped JSON)
                                        ▼
Keeping Time Tracker <──(4. Bulk Upload)── script.py (Python)      

---

## 🛠️ Setup Instructions

### 1. Prerequisites
- Python 3.8+
- Active Keeping Account with API Access

### 2. Installation
Clone this repository and install the dependencies:
git clone https://github.com/gpasents/keepingbot.git
cd keepingbot
pip install requests python-dotenv

### 3. Environment Configuration
Create a `.env` file in the root directory:
KEEPING_ORG_ID="51330"
KEEPING_API_TOKEN="your_personal_access_token_here"

> Security Warning: Never commit your .env file to Git. It is included in .gitignore by default.

---

## 💡 How to Use

### Fastest route: let your Claude Code history fill the week
python timesheet.py                                  # this week, Monday up to today
python timesheet.py --from 2026-12-14 --to 2026-12-18

It reads your Claude Code sessions (`~/.claude/projects`), measures active minutes per Jira ticket,
maps each ticket to a Keeping project and scales every workday to 8 whole hours. It writes
`proposals/<from>_<to>.json` and a `.md` report that explains every hour. Nothing is uploaded:
check it with `python script.py --input proposals/<file>.json --dry-run`, then run it without `--dry-run`.
To correct a week that is already in Keeping: `python timesheet.py --ignore-existing ...` then
`python script.py --input proposals/<file>.json --replace` (shows the changes, asks y/N, only touches the days in the file).

How a ticket finds its Keeping project, first match wins:
1. `overrides` in `rules.json`
2. the Jira field "Keeping project" on the ticket
3. your most recent Keeping booking whose note lists the ticket
4. the "Keeping project" field on its parent (epic, theme)
5. your most recent booking of a sibling (same parent)
6. the "Keeping project" field on a sibling

`rules.json` also holds: which session folders are work or personal, keyword rules for sessions
without a ticket key (e.g. regression work → EE-16859), and the default task per project.
Jira lookups reuse the read-only Atlassian credentials in `jira_env_file`; without them it maps from your bookings only.
Personal sessions are skipped; desktop-app chats count only when they mention a ticket.
Time outside Claude (meetings, calls) is not seen: it is spread over the day's tickets by the scaling to 8h.

### Step 0: Refresh your project/task list (first time, and whenever you get a new project)
python script.py --refresh-tasks

This reads every project you can book on, with its tasks, straight from Keeping (no admin
rights needed) and writes `tasks.json` plus `rovo_matrix.txt`, the matrix block for the Rovo prompt.

### Step 1: Run the Rovo Prompt
1. Open Rovo AI in Jira or Confluence.
2. Paste the Rovo prompt from the Confluence page (or `rovo_prompt.txt`), with the matrix from `rovo_matrix.txt` at the bottom.
3. Answer Rovo's questions: date range, the proposed ticket mapping, and off-Jira time (sick, vacation, meetings).
4. Copy the generated JSON block from Rovo.

### Step 2: Save the JSON Data
Paste the copied JSON into `input.json` next to the script.

### Step 3: Check, then upload
python script.py --dry-run   # summary per day, validation, nothing uploaded
python script.py             # same checks, then asks before uploading

---

## ⚙️ How It Works

- Blocks the upload on errors: missing fields, bad dates, non-positive hours, or a project/task pair not in `tasks.json`.
- Warns about days that are not 8h, weekend entries and weeks over 40h.
- Reads what is already in Keeping for those days and skips any entry with the same date, project and task, so a rerun never doubles hours.
- Shows a per-day summary with project and task names, and uploads only after you answer `y`.
- Tests: `python -m unittest test_script test_timesheet`

---

## 📄 Example Input JSON (input.json)

[
  {
    "project_id": 518369,
    "task_id": 300109,
    "date": "2026-09-21",
    "hours": 8,
    "note": "EE-16133: Create new custom GC click endpoint"
  }
]