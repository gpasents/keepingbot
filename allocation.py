"""Turn active minutes per Keeping project/task into whole-hour entries of 8 hours a day."""

import datetime as dt
import math

HOURS_PER_DAY = 8
ABSENCE_PROJECT = 459247
NATIONAL_HOLIDAY_TASK = 270669


def _easter(year):
    # Anonymous Gregorian algorithm (Meeus/Jones/Butcher).
    a, b, c = year % 19, year // 100, year % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = (h + l - 7 * m + 114) % 31 + 1
    return dt.date(year, month, day)


def dutch_holidays(year):
    """Dutch public holidays as booked at the company (Liberation Day every year)."""
    easter = _easter(year)
    kings_day = dt.date(year, 4, 27)
    if kings_day.weekday() == 6:  # moves to Saturday when it falls on a Sunday
        kings_day = dt.date(year, 4, 26)
    return {
        dt.date(year, 1, 1),
        easter - dt.timedelta(days=2),
        easter + dt.timedelta(days=1),
        kings_day,
        dt.date(year, 5, 5),
        easter + dt.timedelta(days=39),
        easter + dt.timedelta(days=50),
        dt.date(year, 12, 25),
        dt.date(year, 12, 26),
    }


def allocate_day(minutes, target_hours):
    """Whole hours per key, proportional to minutes, summing exactly to target_hours."""
    total = sum(minutes.values())
    if target_hours <= 0 or total <= 0:
        return {}
    shares = {key: m * target_hours / total for key, m in minutes.items()}
    hours = {key: math.floor(share) for key, share in shares.items()}
    leftover = target_hours - sum(hours.values())
    by_remainder = sorted(shares, key=lambda key: (shares[key] - hours[key], minutes[key]), reverse=True)
    for key in by_remainder[:leftover]:
        hours[key] += 1
    return {key: h for key, h in hours.items() if h > 0}


def build_entries(per_day, existing_hours, holidays):
    """per_day: {date: {(project_id, task_id): {ticket: minutes}}}.
    Returns (entries, notes). Entries of one project/task share one note listing every
    ticket of the period, so Keeping shows them as one row across the week."""
    notes, daily_hours = [], {}
    for day in sorted(per_day):
        label = day.isoformat()
        booked = existing_hours.get(day, 0)
        if day in holidays:
            if booked == 0:
                daily_hours[day] = {(ABSENCE_PROJECT, NATIONAL_HOLIDAY_TASK): HOURS_PER_DAY}
            continue
        if booked >= HOURS_PER_DAY:
            notes.append(f"{label}: already {booked:g}h in Keeping, nothing proposed")
            continue
        combo_minutes = {combo: sum(tickets.values()) for combo, tickets in per_day[day].items()}
        if not combo_minutes:
            notes.append(f"{label}: no work activity found — absence or off-Claude work? Nothing proposed")
            continue
        if booked:
            notes.append(f"{label}: {booked:g}h already in Keeping, proposing the other {HOURS_PER_DAY - booked:g}h")
        daily_hours[day] = allocate_day(combo_minutes, int(HOURS_PER_DAY - booked))

    used = {combo for hours in daily_hours.values() for combo in hours}
    tickets_per_combo = {combo: set() for combo in used}
    for day, combos in per_day.items():
        for combo, tickets in combos.items():
            if combo in used:
                tickets_per_combo[combo].update(tickets)

    entries = []
    for day in sorted(daily_hours):
        for combo, hours in sorted(daily_hours[day].items(), key=lambda item: (-item[1], item[0])):
            note = ", ".join(sorted(tickets_per_combo[combo])) or "National Holiday"
            entries.append({"project_id": combo[0], "task_id": combo[1], "date": day.isoformat(), "hours": hours, "note": note})
    return entries, notes
