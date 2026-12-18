"""Decide which Keeping project and task a Jira ticket belongs to."""

from activity import extract_keys

# Walk at most this far up the parent chain (story -> epic -> theme).
MAX_ANCESTORS = 3


def match_keeping_project(value, matrix):
    """Keeping project id for a Jira 'Keeping project' value such as 'GCP: Zakelijk'."""
    if not value:
        return None
    wanted = value.strip().lower()
    for row in matrix:
        if row["project_name"].rsplit(" - ", 1)[0].strip().lower() == wanted:
            return row["project_id"]
    return None


def default_task(project_id, matrix, default_tasks):
    tasks = [row for row in matrix if row["project_id"] == project_id]
    preferred = default_tasks.get(project_id)
    if any(row["task_id"] == preferred for row in tasks):
        return preferred
    for row in tasks:
        if row["task_name"].lower() == "all work":
            return row["task_id"]
    return tasks[0]["task_id"] if tasks else None


def history_from_entries(entries, prefixes):
    """{ticket: (project_id, task_id)} from your earlier Keeping entries, whose notes list ticket keys.
    Your most recent booking wins (projects get re-scoped); within one day, the one with most hours."""
    latest = {}
    for entry in entries:
        rank = (entry.get("date", ""), entry.get("hours") or 0)
        for ticket in extract_keys(entry.get("note") or "", prefixes):
            if ticket not in latest or rank > latest[ticket][0]:
                latest[ticket] = (rank, (entry["project_id"], entry["task_id"]))
    return {ticket: combo for ticket, (_, combo) in latest.items()}


def _ancestors(ticket, jira):
    chain, current = [], (jira.get(ticket) or {}).get("parent")
    while current and len(chain) < MAX_ANCESTORS:
        chain.append(current)
        current = (jira.get(current) or {}).get("parent")
    return chain


def resolve(ticket, jira, history, overrides, matrix, default_tasks):
    """(project_id, task_id, why) or None. Order: override, the ticket's own Jira field,
    your earlier bookings of it, a parent's Jira field, your earlier bookings of a sibling,
    a sibling's Jira field (siblings: tickets already looked up that share the parent)."""
    if ticket in overrides:
        return overrides[ticket]["project_id"], overrides[ticket]["task_id"], "override"

    def from_field(key):
        project_id = match_keeping_project((jira.get(key) or {}).get("keeping"), matrix)
        return (project_id, default_task(project_id, matrix, default_tasks)) if project_id else None

    own = from_field(ticket)
    if own:
        return (*own, f"Jira field on {ticket}")
    if ticket in history:
        return (*history[ticket], f"your earlier bookings of {ticket}")
    for ancestor in _ancestors(ticket, jira):
        found = from_field(ancestor)
        if found:
            return (*found, f"Jira field on parent {ancestor}")
    parent = (jira.get(ticket) or {}).get("parent")
    if parent:
        for sibling in sorted(history):
            if (jira.get(sibling) or {}).get("parent") == parent:
                return (*history[sibling], f"your earlier bookings of {sibling} (same parent {parent})")
        for sibling, info in sorted(jira.items()):
            if sibling != ticket and info.get("parent") == parent:
                found = from_field(sibling)
                if found:
                    return (*found, f"Jira field on {sibling} (same parent {parent})")
    return None
