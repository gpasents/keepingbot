import unittest

import script

MATRIX = [
    {"project_name": "GCP: Other changes - GEA", "project_id": 518012, "task_name": "All work", "task_id": 261632},
    {"project_name": "Internal: Absence - Internal", "project_id": 459247, "task_name": "Sick", "task_id": 269331},
]


def entry(date="2026-12-07", hours=8, project_id=518012, task_id=261632, note="GCP-1"):
    return {"project_id": project_id, "task_id": task_id, "date": date, "hours": hours, "note": note}


class ValidateEntriesTests(unittest.TestCase):
    def test_validate_entries_when_entries_are_valid_should_return_no_errors(self):
        # Arrange
        entries = [entry(hours=5), entry(hours=3, project_id=459247, task_id=269331)]

        # Act
        errors, warnings = script.validate_entries(entries, MATRIX)

        # Assert
        self.assertEqual(errors, [])
        self.assertEqual(warnings, [])

    def test_validate_entries_when_project_task_combination_is_unknown_should_return_error(self):
        # Arrange
        entries = [entry(task_id=269331)]

        # Act
        errors, _ = script.validate_entries(entries, MATRIX)

        # Assert
        self.assertEqual(len(errors), 1)
        self.assertIn("518012/269331", errors[0])

    def test_validate_entries_when_field_is_missing_should_return_error(self):
        # Arrange
        bad = entry()
        del bad["task_id"]

        # Act
        errors, _ = script.validate_entries([bad], MATRIX)

        # Assert
        self.assertEqual(len(errors), 1)
        self.assertIn("task_id", errors[0])

    def test_validate_entries_when_date_is_malformed_should_return_error(self):
        # Arrange
        entries = [entry(date="07-12-2026")]

        # Act
        errors, _ = script.validate_entries(entries, MATRIX)

        # Assert
        self.assertEqual(len(errors), 1)
        self.assertIn("07-12-2026", errors[0])

    def test_validate_entries_when_hours_are_not_positive_should_return_error(self):
        # Arrange
        entries = [entry(hours=0)]

        # Act
        errors, _ = script.validate_entries(entries, MATRIX)

        # Assert
        self.assertEqual(len(errors), 1)
        self.assertIn("hours", errors[0])

    def test_validate_entries_when_day_does_not_total_eight_should_warn(self):
        # Arrange
        entries = [entry(hours=6)]

        # Act
        errors, warnings = script.validate_entries(entries, MATRIX)

        # Assert
        self.assertEqual(errors, [])
        self.assertEqual(warnings, ["2026-12-07 totals 6h, expected 8h"])

    def test_validate_entries_when_date_is_weekend_should_warn(self):
        # Arrange
        entries = [entry(date="2026-12-05")]

        # Act
        _, warnings = script.validate_entries(entries, MATRIX)

        # Assert
        self.assertEqual(warnings, ["2026-12-05 is a Saturday"])

    def test_validate_entries_when_week_exceeds_forty_hours_should_warn(self):
        # Arrange
        entries = [entry(date=f"2026-12-{day:02d}", hours=9) for day in range(7, 12)]

        # Act
        _, warnings = script.validate_entries(entries, MATRIX)

        # Assert
        self.assertIn("week 2026-W50 totals 45h, more than 40h", warnings)


class SplitAlreadyBookedTests(unittest.TestCase):
    def test_split_already_booked_when_keeping_has_same_day_project_and_task_should_skip_entry(self):
        # Arrange
        entries = [entry(), entry(project_id=459247, task_id=269331)]
        existing = [{"date": "2026-12-07", "project_id": 518012, "task_id": 261632, "hours": 8}]

        # Act
        to_upload, skipped = script.split_already_booked(entries, existing)

        # Assert
        self.assertEqual(to_upload, [entries[1]])
        self.assertEqual(skipped, [entries[0]])


class PlanReplacementTests(unittest.TestCase):
    def test_plan_replacement_when_keeping_differs_should_update_create_and_delete_per_day(self):
        # Arrange
        desired = [
            entry(date="2026-12-14", hours=5, note="GCP-1"),
            entry(date="2026-12-14", hours=3, project_id=459247, task_id=269331, note="sick"),
        ]
        existing = [
            {"id": 1, "date": "2026-12-14", "project_id": 518012, "task_id": 261632, "hours": 4, "note": "GCP-1, EE-9"},
            {"id": 2, "date": "2026-12-14", "project_id": 436978, "task_id": 261636, "hours": 4, "note": "EE-9"},
            {"id": 3, "date": "2026-12-15", "project_id": 436978, "task_id": 261636, "hours": 8, "note": "other week"},
        ]

        # Act
        creates, updates, deletes = script.plan_replacement(desired, existing)

        # Assert
        self.assertEqual(creates, [desired[1]])
        self.assertEqual(updates, [(1, {"hours": 5, "note": "GCP-1"})])
        self.assertEqual(deletes, [existing[1]])

    def test_plan_replacement_when_keeping_already_matches_should_do_nothing(self):
        # Arrange
        desired = [entry(date="2026-12-14", hours=8, note="GCP-1")]
        existing = [{"id": 1, "date": "2026-12-14", "project_id": 518012, "task_id": 261632, "hours": 8, "note": "GCP-1"}]

        # Act
        result = script.plan_replacement(desired, existing)

        # Assert
        self.assertEqual(result, ([], [], []))


class BuildMatrixTests(unittest.TestCase):
    def test_build_matrix_when_projects_have_task_assignments_should_return_one_row_per_assignment(self):
        # Arrange
        projects = [
            {
                "id": 518012,
                "name": "GCP: Other changes",
                "client": {"name": "GEA"},
                "state": "active",
                "task_assignments": [{"task_id": 261632}, {"task_id": 300109}],
            }
        ]
        task_names = {261632: "All work", 300109: "Planning & Coördinate"}

        # Act
        rows = script.build_matrix(projects, task_names)

        # Assert
        self.assertEqual(
            rows,
            [
                {"project_name": "GCP: Other changes - GEA", "project_id": 518012, "task_name": "All work", "task_id": 261632},
                {"project_name": "GCP: Other changes - GEA", "project_id": 518012, "task_name": "Planning & Coördinate", "task_id": 300109},
            ],
        )

    def test_format_matrix_for_prompt_when_project_has_several_tasks_should_put_them_on_one_line(self):
        # Arrange
        rows = [
            {"project_name": "GCP: Other changes - GEA", "project_id": 518012, "task_name": "All work", "task_id": 261632},
            {"project_name": "GCP: Other changes - GEA", "project_id": 518012, "task_name": "Solution Design", "task_id": 300110},
        ]

        # Act
        text = script.format_matrix_for_prompt(rows)

        # Assert
        self.assertEqual(text, "518012 | GCP: Other changes - GEA | 261632 All work; 300110 Solution Design")


if __name__ == "__main__":
    unittest.main()
