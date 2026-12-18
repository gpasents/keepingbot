# keepingbot
Fills Keeping (time tracking at Energy Essentials) from Jira/Claude Code activity and uploads it via the Keeping API.
Two routes: `timesheet.py` proposes a week from Claude Code session history; the Rovo prompt (Confluence KB page 1413906492) produces `input.json`.

## Commands
- `python timesheet.py [--from YYYY-MM-DD --to YYYY-MM-DD]` — proposal + report in `proposals/` (default: this week to today). Uploads nothing.
- `python script.py --input proposals/<f>.json --dry-run` — validate, show per-day summary, skip already-booked; without `--dry-run` asks y/N then uploads.
- `python script.py --refresh-tasks` — rebuild `tasks.json` + `rovo_matrix.txt` from Keeping (run when a project is added).
- `python -m unittest test_script test_timesheet` — all tests (stdlib unittest; pytest not installed).

## Files
- `script.py` — Keeping client, validation, duplicate skip, upload, task refresh.
- `timesheet.py` — CLI glue: reads transcripts, Jira, Keeping history; writes proposal JSON + MD report.
- `activity.py` — transcript events → active minutes per day per ticket (parallel sessions split, not doubled).
- `mapping.py` — ticket → Keeping project/task (override > Jira field > own history > parent field > sibling history > sibling field).
- `allocation.py` — whole hours summing to 8/day (largest remainder), merged notes per project/task, NL holidays computed.
- `rules.json` — prefixes, work/personal folder patterns, keyword rules, default tasks, overrides, Jira env path.
- `rovo_prompt.txt` / `rovo_matrix.txt` — Rovo prompt text with the full matrix (gitignored *.txt).
- `.env` — KEEPING_ORG_ID, KEEPING_API_TOKEN (never commit). `input.json`, `tasks.json`, `proposals/` are gitignored.

## Key decisions
- Not a Keeping admin: `/projects` works, `/tasks` list is 403, but `/tasks/{id}` works → names fetched one by one.
- Jira field "Keeping project" = customfield_10281; GCP stories often lack it, so history and siblings fill the gap.
- Most recent booking wins over most hours: projects get re-scoped (PPA moved Consument → Other changes in Dec 2026).
- Tool-input keys ignore file bodies (content/new_string/heredocs): those mention tickets that were not worked on.
- Tickets under 5 min over the period are passing mentions and are dropped.
- Unmapped tickets and keyless sessions are left out; mapped work is scaled to fill 8h.
- Regression automation is the user's side project: never booked, never billed to Green Choice (rules.json `excluded_tickets` + keyword rule -> `(excluded)`).
- Regression automation is the user's side project: never booked, never billed to Green Choice (rules.json `excluded_tickets` + keyword rule → `(excluded)`).

## Gotchas
- Keeping `time-entries` reads per day with `?date=`; `from`/`to` params are ignored.
- Windows console: stdout reconfigured to UTF-8 (task names contain "ö").
- Session transcripts can be 90 MB; only files modified since `--from` are read.

@HANDOFF.md
