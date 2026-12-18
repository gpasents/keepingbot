import datetime as dt
import unittest

import activity
import allocation
import mapping

TZ = dt.timezone(dt.timedelta(hours=1))


def at(day, hour, minute=0):
    return dt.datetime(2026, 12, day, hour, minute, tzinfo=TZ)


MATRIX = [
    {"project_name": "GCP: Other changes - Groene Energie Administratie", "project_id": 518012, "task_name": "All work", "task_id": 261632},
    {"project_name": "GCP: Other changes - Groene Energie Administratie", "project_id": 518012, "task_name": "Solution Design", "task_id": 300110},
    {"project_name": "Internal: Platform Development - Internal", "project_id": 436978, "task_name": "Planning & Coördinate", "task_id": 300109},
    {"project_name": "Internal: Platform Development - Internal", "project_id": 436978, "task_name": "Software Development", "task_id": 261636},
    {"project_name": "GCP: Consument - Groene Energie Administratie", "project_id": 518369, "task_name": "All work", "task_id": 261632},
]


class ExtractKeysTests(unittest.TestCase):
    def test_extract_keys_when_text_mentions_known_and_unknown_prefixes_should_return_known_only(self):
        # Arrange
        text = "Look at GCP-4812 and EEOC-768, not UTF-8 or SHA-256 or VTX_V2026"

        # Act
        keys = activity.extract_keys(text, {"GCP", "EEOC", "EE"})

        # Assert
        self.assertEqual(keys, ["GCP-4812", "EEOC-768"])


class SessionEventsTests(unittest.TestCase):
    def test_session_events_when_tool_writes_file_content_should_ignore_keys_in_that_content(self):
        # Arrange
        lines = [
            '{"type":"user","timestamp":"2026-12-14T09:00:00Z","message":{"content":"work on GCP-1"}}',
            '{"type":"assistant","timestamp":"2026-12-14T09:01:00Z","message":{"content":[{"type":"tool_use","input":{"file_path":"C:/x/EE-2/a.txt","content":"GCP-3"}}]}}',
            '{"type":"user","timestamp":"2026-12-14T09:02:00Z","message":{"content":[{"type":"tool_result","content":"GCP-4"}]}}',
        ]

        # Act
        events = activity.session_events(lines, {"GCP", "EE"})

        # Assert
        self.assertEqual([e.keys for e in events], [["GCP-1"], ["EE-2"], []])
        self.assertEqual([e.text for e in events], ["work on GCP-1", "", ""])


    def test_session_events_when_shell_command_has_heredoc_should_ignore_keys_in_the_heredoc_body(self):
        # Arrange
        lines = [
            '{"type":"assistant","timestamp":"2026-12-14T09:01:00Z","message":{"content":[{"type":"tool_use","input":{"command":"cd 3/EEOC-7 && cat > t.py <<EOF\\nOPS-100\\nEOF"}}]}}',
        ]

        # Act
        events = activity.session_events(lines, {"EEOC", "OPS"})

        # Assert
        self.assertEqual(events[0].keys, ["EEOC-7"])


class ActiveMinutesTests(unittest.TestCase):
    def test_active_minutes_when_events_are_close_should_count_the_span_for_the_current_ticket(self):
        # Arrange
        session = [
            activity.Event(at(14, 9, 0), ["GCP-1"], ""),
            activity.Event(at(14, 9, 10), [], ""),
            activity.Event(at(14, 9, 20), ["EE-2"], ""),
            activity.Event(at(14, 9, 30), [], ""),
        ]

        # Act
        minutes = activity.active_minutes([session])

        # Assert
        self.assertEqual(minutes, {dt.date(2026, 12, 14): {"GCP-1": 20.0, "EE-2": 15.0}})

    def test_active_minutes_when_gap_is_long_should_not_count_the_gap(self):
        # Arrange
        session = [activity.Event(at(14, 9, 0), ["GCP-1"], ""), activity.Event(at(14, 11, 0), [], "")]

        # Act
        minutes = activity.active_minutes([session])

        # Assert
        self.assertEqual(minutes, {dt.date(2026, 12, 14): {"GCP-1": 10.0}})

    def test_active_minutes_when_two_sessions_overlap_should_split_the_slot_instead_of_double_counting(self):
        # Arrange
        first = [activity.Event(at(14, 9, 0), ["GCP-1"], ""), activity.Event(at(14, 9, 5), [], "")]
        second = [activity.Event(at(14, 9, 0), ["EE-2"], ""), activity.Event(at(14, 9, 5), [], "")]

        # Act
        minutes = activity.active_minutes([first, second])

        # Assert
        self.assertEqual(minutes, {dt.date(2026, 12, 14): {"GCP-1": 5.0, "EE-2": 5.0}})

    def test_active_minutes_when_session_has_no_key_should_use_keyword_rule_or_unattributed(self):
        # Arrange
        regression = [activity.Event(at(14, 9, 0), [], "run the regression set"), activity.Event(at(14, 9, 5), [], "")]
        other = [activity.Event(at(14, 10, 0), [], "check Postman credits"), activity.Event(at(14, 10, 5), [], "")]

        # Act
        minutes = activity.active_minutes([regression, other], keyword_rules=[("regression", "EE-16859")])

        # Assert
        self.assertEqual(minutes, {dt.date(2026, 12, 14): {"EE-16859": 10.0, activity.UNATTRIBUTED: 10.0}})

    def test_active_minutes_when_key_appears_later_should_attribute_earlier_events_to_that_key(self):
        # Arrange
        session = [activity.Event(at(14, 9, 0), [], "hi"), activity.Event(at(14, 9, 5), ["GCP-1"], "")]

        # Act
        minutes = activity.active_minutes([session])

        # Assert
        self.assertEqual(minutes, {dt.date(2026, 12, 14): {"GCP-1": 10.0}})


class DropExcludedTests(unittest.TestCase):
    def test_drop_excluded_when_ticket_is_side_work_should_remove_it_so_it_is_never_booked(self):
        # Arrange
        minutes = {dt.date(2026, 12, 14): {"GCP-1": 60.0, "EE-16859": 30.0, activity.EXCLUDED: 20.0}}

        # Act
        kept = activity.drop_excluded(minutes, {"EE-16859"})

        # Assert
        self.assertEqual(kept, {dt.date(2026, 12, 14): {"GCP-1": 60.0}})


class MatchKeepingProjectTests(unittest.TestCase):
    def test_match_keeping_project_when_jira_value_differs_in_case_should_match_by_name(self):
        # Act
        project_id = mapping.match_keeping_project("Internal: platform development", MATRIX)

        # Assert
        self.assertEqual(project_id, 436978)

    def test_match_keeping_project_when_value_is_unknown_should_return_none(self):
        # Act
        project_id = mapping.match_keeping_project("Nope: nothing", MATRIX)

        # Assert
        self.assertIsNone(project_id)


class ResolveTests(unittest.TestCase):
    def setUp(self):
        self.jira = {
            "GCP-1": {"keeping": None, "parent": "GCP-100"},
            "GCP-2": {"keeping": None, "parent": "GCP-100"},
            "GCP-100": {"keeping": None, "parent": None},
            "EE-5": {"keeping": "Internal: platform development", "parent": None},
            "GCP-3": {"keeping": None, "parent": "GCP-300"},
            "GCP-300": {"keeping": "GCP: Consument", "parent": None},
        }
        self.history = {"GCP-2": (518012, 261632)}
        self.default_tasks = {436978: 261636}

    def resolve(self, ticket, overrides=None):
        return mapping.resolve(ticket, self.jira, self.history, overrides or {}, MATRIX, self.default_tasks)

    def test_resolve_when_override_exists_should_use_override(self):
        # Act
        result = self.resolve("EE-5", overrides={"EE-5": {"project_id": 518369, "task_id": 261632}})

        # Assert
        self.assertEqual(result, (518369, 261632, "override"))

    def test_resolve_when_ticket_has_keeping_field_should_use_it_with_default_task(self):
        # Act
        result = self.resolve("EE-5")

        # Assert
        self.assertEqual(result, (436978, 261636, "Jira field on EE-5"))

    def test_resolve_when_ticket_was_booked_before_should_reuse_that_booking(self):
        # Act
        result = self.resolve("GCP-2")

        # Assert
        self.assertEqual(result, (518012, 261632, "your earlier bookings of GCP-2"))

    def test_resolve_when_parent_has_keeping_field_should_use_parent(self):
        # Act
        result = self.resolve("GCP-3")

        # Assert
        self.assertEqual(result, (518369, 261632, "Jira field on parent GCP-300"))

    def test_resolve_when_sibling_was_booked_before_should_reuse_sibling_booking(self):
        # Act
        result = self.resolve("GCP-1")

        # Assert
        self.assertEqual(result, (518012, 261632, "your earlier bookings of GCP-2 (same parent GCP-100)"))

    def test_resolve_when_sibling_has_keeping_field_should_use_sibling_field(self):
        # Arrange
        self.jira["OPS-1"] = {"keeping": None, "parent": "OPS-100"}
        self.jira["OPS-2"] = {"keeping": "Internal: platform development", "parent": "OPS-100"}

        # Act
        result = self.resolve("OPS-1")

        # Assert
        self.assertEqual(result, (436978, 261636, "Jira field on OPS-2 (same parent OPS-100)"))

    def test_resolve_when_nothing_is_known_should_return_none(self):
        # Act
        result = self.resolve("OPS-9")

        # Assert
        self.assertIsNone(result)


class HistoryTests(unittest.TestCase):
    def test_history_from_entries_when_ticket_booked_on_several_combos_should_pick_most_recent(self):
        # Arrange
        entries = [
            {"date": "2026-11-02", "project_id": 518369, "task_id": 261632, "hours": 8, "note": "GCP-1"},
            {"date": "2026-12-01", "project_id": 518012, "task_id": 261632, "hours": 1, "note": "GCP-1, EE-2"},
            {"date": "2026-12-02", "project_id": 518012, "task_id": 261632, "hours": 3, "note": None},
        ]

        # Act
        history = mapping.history_from_entries(entries, {"GCP", "EE"})

        # Assert
        self.assertEqual(history, {"GCP-1": (518012, 261632), "EE-2": (518012, 261632)})

    def test_history_from_entries_when_same_day_has_two_combos_should_pick_most_hours(self):
        # Arrange
        entries = [
            {"date": "2026-12-01", "project_id": 518369, "task_id": 261632, "hours": 1, "note": "GCP-1"},
            {"date": "2026-12-01", "project_id": 518012, "task_id": 261632, "hours": 3, "note": "GCP-1"},
        ]

        # Act
        history = mapping.history_from_entries(entries, {"GCP"})

        # Assert
        self.assertEqual(history, {"GCP-1": (518012, 261632)})


class DropPassingMentionsTests(unittest.TestCase):
    def test_drop_passing_mentions_when_ticket_total_is_below_threshold_should_remove_it_everywhere(self):
        # Arrange
        minutes = {
            dt.date(2026, 12, 14): {"GCP-1": 60.0, "GCP-2": 2.0},
            dt.date(2026, 12, 15): {"GCP-2": 2.0, "EE-3": 1.0},
        }

        # Act
        kept = activity.drop_passing_mentions(minutes, min_total=5)

        # Assert
        self.assertEqual(kept, {dt.date(2026, 12, 14): {"GCP-1": 60.0}, dt.date(2026, 12, 15): {}})


class AllocateDayTests(unittest.TestCase):
    def test_allocate_day_when_minutes_are_uneven_should_give_whole_hours_summing_to_target(self):
        # Act
        hours = allocation.allocate_day({"a": 200.0, "b": 100.0, "c": 20.0}, 8)

        # Assert
        self.assertEqual(hours, {"a": 5, "b": 3})

    def test_allocate_day_when_target_is_zero_should_return_nothing(self):
        # Act
        hours = allocation.allocate_day({"a": 200.0}, 0)

        # Assert
        self.assertEqual(hours, {})


class DutchHolidayTests(unittest.TestCase):
    def test_dutch_holidays_when_year_is_2027_should_include_moveable_feasts(self):
        # Act
        holidays = allocation.dutch_holidays(2027)

        # Assert
        self.assertEqual(
            sorted(holidays),
            [
                dt.date(2027, 1, 1), dt.date(2027, 3, 26), dt.date(2027, 3, 29), dt.date(2027, 4, 27),
                dt.date(2027, 5, 5), dt.date(2027, 5, 6), dt.date(2027, 5, 17), dt.date(2027, 12, 25),
                dt.date(2027, 12, 26),
            ],
        )


class BuildEntriesTests(unittest.TestCase):
    def test_build_entries_when_combo_spans_days_should_share_one_merged_note(self):
        # Arrange
        combo = (518012, 261632)
        per_day = {
            dt.date(2026, 12, 14): {combo: {"GCP-1": 300.0}, (518369, 261632): {"GCP-9": 100.0}},
            dt.date(2026, 12, 15): {combo: {"GCP-2": 60.0}},
        }

        # Act
        entries, notes = allocation.build_entries(per_day, existing_hours={}, holidays=set())

        # Assert
        self.assertEqual(
            entries,
            [
                {"project_id": 518012, "task_id": 261632, "date": "2026-12-14", "hours": 6, "note": "GCP-1, GCP-2"},
                {"project_id": 518369, "task_id": 261632, "date": "2026-12-14", "hours": 2, "note": "GCP-9"},
                {"project_id": 518012, "task_id": 261632, "date": "2026-12-15", "hours": 8, "note": "GCP-1, GCP-2"},
            ],
        )
        self.assertEqual(notes, [])

    def test_build_entries_when_day_is_partly_booked_should_fill_only_the_rest(self):
        # Arrange
        per_day = {dt.date(2026, 12, 14): {(518012, 261632): {"GCP-1": 60.0}}}

        # Act
        entries, notes = allocation.build_entries(per_day, existing_hours={dt.date(2026, 12, 14): 5}, holidays=set())

        # Assert
        self.assertEqual(entries[0]["hours"], 3)
        self.assertEqual(notes, ["2026-12-14: 5h already in Keeping, proposing the other 3h"])

    def test_build_entries_when_day_is_holiday_should_book_national_holiday(self):
        # Arrange
        day = dt.date(2026, 12, 25)

        # Act
        entries, _ = allocation.build_entries({day: {}}, existing_hours={}, holidays={day})

        # Assert
        self.assertEqual(entries, [{"project_id": 459247, "task_id": 270669, "date": "2026-12-25", "hours": 8, "note": "National Holiday"}])

    def test_build_entries_when_workday_has_no_activity_should_report_it(self):
        # Arrange
        day = dt.date(2026, 12, 16)

        # Act
        entries, notes = allocation.build_entries({day: {}}, existing_hours={}, holidays=set())

        # Assert
        self.assertEqual(entries, [])
        self.assertEqual(notes, ["2026-12-16: no work activity found — absence or off-Claude work? Nothing proposed"])


if __name__ == "__main__":
    unittest.main()
