"""Turn Claude Code session transcripts into active minutes per day per Jira ticket."""

import datetime as dt
import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field

UNATTRIBUTED = "(no ticket)"
# Label for side work (keyword rule target): never booked, and its time is not scaled into other work.
EXCLUDED = "(excluded)"
KEY_PATTERN = re.compile(r"\b([A-Z][A-Z0-9]{1,9})-(\d{1,6})\b")
SYSTEM_BLOCK = re.compile(r"<system-reminder>.*?</system-reminder>", re.DOTALL)
# Tool inputs that carry file bodies or prose: ticket keys there are content, not what you worked on.
IGNORED_TOOL_FIELDS = {"content", "new_string", "old_string", "edits", "text", "widget_code", "script", "prompt", "body"}
# A gap longer than this between two events in one session counts as a break.
MAX_GAP = dt.timedelta(minutes=15)
# Time credited after the last event of a run of activity (reading the answer, acting on it).
TAIL = dt.timedelta(minutes=5)


@dataclass
class Event:
    ts: dt.datetime
    keys: list = field(default_factory=list)
    text: str = ""


def extract_keys(text, prefixes):
    return [f"{p}-{n}" for p, n in KEY_PATTERN.findall(text or "") if p in prefixes]


def _tool_input_keys(value, prefixes):
    if isinstance(value, dict):
        return [
            k
            for name, v in value.items()
            if name not in IGNORED_TOOL_FIELDS
            # A heredoc body in a shell command is file content too.
            for k in _tool_input_keys(v.split("<<", 1)[0] if name == "command" and isinstance(v, str) else v, prefixes)
        ]
    if isinstance(value, list):
        return [k for v in value for k in _tool_input_keys(v, prefixes)]
    return extract_keys(value, prefixes) if isinstance(value, str) else []


def session_events(lines, prefixes):
    """Events of one transcript (.jsonl lines): your messages and Claude's tool calls."""
    events = []
    for line in lines:
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if record.get("type") not in ("user", "assistant") or not record.get("timestamp"):
            continue
        ts = dt.datetime.fromisoformat(record["timestamp"].replace("Z", "+00:00")).astimezone()
        content = (record.get("message") or {}).get("content")
        blocks = [{"type": "text", "text": content}] if isinstance(content, str) else (content or [])
        text, keys = "", []
        for block in blocks:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "text" and record["type"] == "user":
                clean = SYSTEM_BLOCK.sub("", block.get("text", ""))
                text += clean
                keys += extract_keys(clean, prefixes)
            elif block.get("type") == "tool_use":
                keys += _tool_input_keys(block.get("input", {}), prefixes)
        events.append(Event(ts, keys, text.strip()))
    return events


def _session_label(session, keyword_rules):
    """Ticket for stretches before any key is seen: the first key, else a keyword rule."""
    for event in session:
        if event.keys:
            return event.keys[0]
    text = " ".join(e.text for e in session)
    for pattern, ticket in keyword_rules:
        if re.search(pattern, text, re.IGNORECASE):
            return ticket
    return UNATTRIBUTED


def _labelled_minutes(session, keyword_rules):
    """Yield (minute, ticket) for every active minute of one session."""
    session = sorted(session, key=lambda e: e.ts)
    current = _session_label(session, keyword_rules)
    for index, event in enumerate(session):
        if event.keys:
            current = event.keys[-1]
        start = event.ts.replace(second=0, microsecond=0)
        following = session[index + 1].ts if index + 1 < len(session) else None
        end = following if following is not None and following - event.ts <= MAX_GAP else event.ts + TAIL
        minute = start
        while minute < end:
            yield minute, current
            minute += dt.timedelta(minutes=1)


def active_minutes(sessions, keyword_rules=()):
    """{date: {ticket: minutes}}. A minute shared by parallel sessions is split, never double counted."""
    labels_per_minute = defaultdict(set)
    for session in sessions:
        for minute, ticket in _labelled_minutes(session, keyword_rules):
            labels_per_minute[minute].add(ticket)
    result = defaultdict(Counter)
    for minute, labels in labels_per_minute.items():
        for ticket in labels:
            result[minute.date()][ticket] += 1.0 / len(labels)
    return {day: {t: round(m, 2) for t, m in tickets.items()} for day, tickets in result.items()}


def drop_passing_mentions(minutes, min_total):
    """Remove tickets with less than min_total minutes over the whole period: those were
    mentioned in passing (a list, a link), not worked on."""
    totals = Counter()
    for tickets in minutes.values():
        totals.update(tickets)
    return {day: {t: m for t, m in tickets.items() if totals[t] >= min_total} for day, tickets in minutes.items()}


def drop_excluded(minutes, excluded_tickets):
    """Remove side work: the excluded label and tickets that must never be booked."""
    excluded = set(excluded_tickets) | {EXCLUDED}
    return {day: {t: m for t, m in tickets.items() if t not in excluded} for day, tickets in minutes.items()}
