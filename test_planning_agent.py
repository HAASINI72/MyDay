import unittest
from datetime import date, datetime, time
from types import SimpleNamespace
from unittest.mock import Mock, patch

from google.genai import types

import agents.planning_agent as planning_agent
import services.gemini_service as gemini_service
from services.event_service import (
    AuthenticationRequiredError as EventAuthenticationRequiredError,
    EventDatabaseError,
)
from services.reminder_service import (
    AuthenticationRequiredError as ReminderAuthenticationRequiredError,
    ReminderDatabaseError,
)
from services.task_service import (
    AuthenticationRequiredError as TaskAuthenticationRequiredError,
    TaskDatabaseError,
)


def _tool_call_response(function_calls):
    model_content = types.Content(
        role="model",
        parts=[
            types.Part.from_function_call(
                name=call.name,
                args=call.args,
            )
            for call in function_calls
        ],
    )
    return SimpleNamespace(
        function_calls=function_calls,
        candidates=[SimpleNamespace(content=model_content)],
        text=None,
    )


class PlanningAgentTests(unittest.TestCase):
    def setUp(self):
        self.events_patcher = patch.object(
            planning_agent.event_service,
            "get_user_events",
            return_value=[],
        )
        self.mock_get_events = self.events_patcher.start()
        self.addCleanup(self.events_patcher.stop)

    def test_exactly_one_read_only_declaration(self):
        declarations = planning_agent.PLANNING_FUNCTION_DECLARATIONS
        self.assertEqual(len(declarations), 1)
        declaration = declarations[0]
        self.assertEqual(declaration.name, "get_day_plan")
        properties = declaration.parameters.properties
        self.assertIn("plan_date", properties)
        self.assertNotIn("user_id", properties)

        prohibited = {
            "create_task",
            "update_task",
            "complete_task",
            "delete_task",
            "create_note",
            "update_note",
            "delete_note",
            "create_reminder",
            "update_reminder",
            "complete_reminder",
            "delete_reminder",
        }
        names = {item.name for item in declarations}
        self.assertFalse(names & prohibited)

    def test_valid_and_invalid_plan_dates(self):
        valid = planning_agent.validate_planning_arguments(
            "get_day_plan",
            {"plan_date": "2026-12-05"},
        )
        self.assertEqual(valid["plan_date"], date(2026, 12, 5))
        default = planning_agent.validate_planning_arguments(
            "get_day_plan",
            {},
        )
        self.assertEqual(default["plan_date"], date.today())

        invalid = (
            {"plan_date": "2026-2-05"},
            {"plan_date": "2026-02-30"},
            {"plan_date": "December 5"},
            {"plan_date": 20261205},
            {"plan_date": "2026-12-05", "user_id": 17},
            {"sql": "SELECT 1"},
        )
        for arguments in invalid:
            with self.subTest(arguments=arguments):
                with self.assertRaises(ValueError):
                    planning_agent.validate_planning_arguments(
                        "get_day_plan",
                        arguments,
                    )

    def test_event_classification_for_same_upcoming_past_spanning_and_open_end(self):
        events = [
            {
                "id": 1,
                "title": "Same-day",
                "start_time": datetime(2026, 12, 5, 9),
                "end_time": datetime(2026, 12, 5, 10),
            },
            {
                "id": 2,
                "title": "Upcoming",
                "start_time": datetime(2026, 12, 6, 12),
                "end_time": datetime(2026, 12, 6, 13),
            },
            {
                "id": 3,
                "title": "Spanning",
                "start_time": datetime(2026, 12, 4, 15),
                "end_time": datetime(2026, 12, 6, 16),
            },
            {
                "id": 4,
                "title": "Past",
                "start_time": datetime(2026, 12, 3, 9),
                "end_time": datetime(2026, 12, 3, 10),
            },
            {
                "id": 5,
                "title": "Open ended",
                "start_time": datetime(2026, 12, 4, 11),
                "end_time": None,
            },
        ]
        with (
            patch.object(
                planning_agent.task_service,
                "get_user_tasks",
                return_value=[],
            ),
            patch.object(
                planning_agent.reminder_service,
                "get_user_reminders",
                return_value=[],
            ),
            patch.object(
                planning_agent.event_service,
                "get_user_events",
                return_value=events,
            ),
        ):
            result = planning_agent.dispatch_planning_tool_call(
                "get_day_plan",
                {"plan_date": "2026-12-05"},
            )

        fixed_names = [
            event["title"] for event in result["fixed_events"]
        ]
        upcoming_names = [
            event["title"] for event in result["upcoming_events"]
        ]
        self.assertEqual(
            fixed_names,
            ["Open ended", "Spanning", "Same-day"],
        )
        self.assertEqual(upcoming_names, ["Upcoming"])
        self.assertEqual(
            [event["title"] for event in result["events"]],
            ["Open ended", "Spanning", "Same-day", "Upcoming"],
        )
        self.assertNotIn("Past", fixed_names + upcoming_names)

    def test_multiple_events_sorted_chronologically(self):
        events = [
            {
                "id": 2,
                "title": "Later",
                "start_time": datetime(2026, 12, 5, 15),
                "end_time": None,
            },
            {
                "id": 1,
                "title": "Earlier",
                "start_time": datetime(2026, 12, 5, 8),
                "end_time": datetime(2026, 12, 5, 9),
            },
        ]
        with (
            patch.object(planning_agent.task_service, "get_user_tasks", return_value=[]),
            patch.object(planning_agent.reminder_service, "get_user_reminders", return_value=[]),
            patch.object(
                planning_agent.event_service,
                "get_user_events",
                return_value=events,
            ),
        ):
            result = planning_agent.dispatch_planning_tool_call(
                "get_day_plan",
                {"plan_date": "2026-12-05"},
            )
        self.assertEqual(
            [event["title"] for event in result["fixed_events"]],
            ["Earlier", "Later"],
        )

    def test_mixed_tasks_reminders_and_events_remain_separate(self):
        tasks = [{
            "id": 1,
            "title": "Study",
            "priority": "High",
            "status": "Pending",
            "due_date": date(2026, 12, 5),
            "due_time": time(9),
        }]
        reminders = [{
            "id": 2,
            "title": "Submit form",
            "reminder_at": datetime(2026, 12, 5, 10),
            "status": "Pending",
        }]
        events = [{
            "id": 3,
            "title": "Class",
            "start_time": datetime(2026, 12, 5, 11),
            "end_time": datetime(2026, 12, 5, 12),
        }]
        with (
            patch.object(
                planning_agent.task_service,
                "get_user_tasks",
                side_effect=[tasks, []],
            ),
            patch.object(
                planning_agent.reminder_service,
                "get_user_reminders",
                return_value=reminders,
            ),
            patch.object(
                planning_agent.event_service,
                "get_user_events",
                return_value=events,
            ),
        ):
            result = planning_agent.dispatch_planning_tool_call(
                "get_day_plan",
                {"plan_date": "2026-12-05"},
            )
        self.assertEqual(result["due_today_tasks"][0]["title"], "Study")
        self.assertEqual(result["fixed_reminders"][0]["title"], "Submit form")
        self.assertEqual(result["fixed_events"][0]["title"], "Class")
        self.assertIn("existing commitments", result["result"]["summary"])
        self.assertIn("not a booked", result["result"]["summary"])

    def test_empty_events_list_is_graceful(self):
        with (
            patch.object(planning_agent.task_service, "get_user_tasks", return_value=[]),
            patch.object(planning_agent.reminder_service, "get_user_reminders", return_value=[]),
            patch.object(
                planning_agent.event_service,
                "get_user_events",
                return_value=[],
            ),
        ):
            result = planning_agent.dispatch_planning_tool_call(
                "get_day_plan",
                {"plan_date": "2026-12-05"},
            )
        self.assertEqual(result["fixed_events"], [])
        self.assertEqual(result["upcoming_events"], [])
        self.assertEqual(result["events"], [])

    def test_invalid_event_data_is_ignored_safely(self):
        events = [
            {"id": 1, "title": "Missing start"},
            {
                "id": 2,
                "title": "Bad start",
                "start_time": "not-a-datetime",
                "end_time": None,
            },
            {
                "id": 3,
                "title": "Timezone aware",
                "start_time": "2026-12-05T09:00:00+02:00",
                "end_time": None,
            },
            "not-an-event",
        ]
        with (
            patch.object(planning_agent.task_service, "get_user_tasks", return_value=[]),
            patch.object(planning_agent.reminder_service, "get_user_reminders", return_value=[]),
            patch.object(
                planning_agent.event_service,
                "get_user_events",
                return_value=events,
            ),
        ):
            result = planning_agent.dispatch_planning_tool_call(
                "get_day_plan",
                {"plan_date": "2026-12-05"},
            )
        self.assertTrue(result["ok"])
        self.assertEqual(result["events"], [])

    def test_pending_in_progress_and_reminder_retrieval(self):
        pending = [
            {
                "id": 1,
                "title": "Study",
                "description": "Chapter 4",
                "priority": "High",
                "status": "Pending",
                "due_date": date(2026, 12, 5),
                "due_time": time(9, 0),
            }
        ]
        in_progress = [
            {
                "id": 2,
                "title": "Assignment",
                "description": None,
                "priority": "Medium",
                "status": "In Progress",
                "due_date": None,
                "due_time": None,
            }
        ]
        reminders = [
            {
                "id": 4,
                "title": "Class",
                "description": "Bring notes",
                "reminder_at": datetime(2026, 12, 5, 10, 30),
                "status": "Pending",
            }
        ]
        with (
            patch.object(
                planning_agent.task_service,
                "get_user_tasks",
                side_effect=[pending, in_progress],
            ) as get_tasks,
            patch.object(
                planning_agent.reminder_service,
                "get_user_reminders",
                return_value=reminders,
            ) as get_reminders,
        ):
            result = planning_agent.dispatch_planning_tool_call(
                "get_day_plan",
                {"plan_date": "2026-12-05"},
            )

        self.assertTrue(result["ok"])
        self.assertEqual(
            [call.kwargs for call in get_tasks.call_args_list],
            [{"status": "Pending"}, {"status": "In Progress"}],
        )
        get_reminders.assert_called_once_with()
        self.assertEqual(result["plan_date"], "2026-12-05")
        self.assertEqual(result["due_today_tasks"][0]["id"], 1)
        self.assertEqual(result["in_progress_tasks"][0]["id"], 2)
        self.assertEqual(result["fixed_reminders"][0]["id"], 4)

    def test_overdue_priority_and_reminder_separation(self):
        tasks = [
            {
                "id": 1,
                "title": "High overdue",
                "priority": "High",
                "status": "Pending",
                "due_date": date(2026, 12, 1),
                "due_time": time(8, 0),
            },
            {
                "id": 2,
                "title": "Low future",
                "priority": "Low",
                "status": "Pending",
                "due_date": date(2026, 12, 6),
                "due_time": None,
            },
        ]
        reminders = [
            {
                "id": 8,
                "title": "Fixed meeting",
                "reminder_at": datetime(2026, 12, 5, 14, 0),
                "status": "Pending",
            }
        ]
        with (
            patch.object(
                planning_agent.task_service,
                "get_user_tasks",
                side_effect=[tasks, []],
            ),
            patch.object(
                planning_agent.reminder_service,
                "get_user_reminders",
                return_value=reminders,
            ),
        ):
            result = planning_agent.dispatch_planning_tool_call(
                "get_day_plan",
                {"plan_date": "2026-12-05"},
            )

        self.assertEqual(result["overdue_tasks"][0]["title"], "High overdue")
        self.assertEqual(result["fixed_reminders"][0]["title"], "Fixed meeting")
        self.assertNotIn(
            "Fixed meeting",
            [task["title"] for task in result["flexible_tasks"]],
        )

    def test_duplicate_tasks_are_removed(self):
        shared = {
            "id": 3,
            "title": "Shared",
            "priority": "High",
            "status": "In Progress",
            "due_date": None,
            "due_time": None,
        }
        with (
            patch.object(
                planning_agent.task_service,
                "get_user_tasks",
                side_effect=[[shared], [shared]],
            ),
            patch.object(
                planning_agent.reminder_service,
                "get_user_reminders",
                return_value=[],
            ),
        ):
            result = planning_agent.dispatch_planning_tool_call(
                "get_day_plan",
                {"plan_date": "2026-12-05"},
            )
        self.assertEqual(
            [task["id"] for task in result["pending_tasks"]],
            [3],
        )

    def test_empty_lists_are_graceful(self):
        with (
            patch.object(
                planning_agent.task_service,
                "get_user_tasks",
                return_value=[],
            ),
            patch.object(
                planning_agent.reminder_service,
                "get_user_reminders",
                return_value=[],
            ),
        ):
            result = planning_agent.dispatch_planning_tool_call(
                "get_day_plan",
                {"plan_date": "2026-12-05"},
            )
        self.assertTrue(result["ok"])
        self.assertEqual(result["pending_tasks"], [])
        self.assertEqual(result["reminders"], [])
        self.assertIn("not a booked", result["result"]["summary"])

    def test_upcoming_reminders_and_completed_reminders_are_filtered(self):
        reminders = [
            {
                "id": 10,
                "title": "Tomorrow",
                "reminder_at": datetime(2026, 12, 6, 8),
                "status": "Pending",
            },
            {
                "id": 11,
                "title": "Completed",
                "reminder_at": datetime(2026, 12, 5, 9),
                "status": "Completed",
            },
        ]
        with (
            patch.object(
                planning_agent.task_service,
                "get_user_tasks",
                return_value=[],
            ),
            patch.object(
                planning_agent.reminder_service,
                "get_user_reminders",
                return_value=reminders,
            ),
        ):
            result = planning_agent.dispatch_planning_tool_call(
                "get_day_plan",
                {"plan_date": "2026-12-05"},
            )
        self.assertEqual(
            [item["title"] for item in result["upcoming_reminders"]],
            ["Tomorrow"],
        )
        self.assertEqual(result["fixed_reminders"], [])

    def test_unauthenticated_and_service_errors_are_safe(self):
        errors = (
            TaskAuthenticationRequiredError("secret"),
            TaskDatabaseError("SQL detail"),
            ReminderAuthenticationRequiredError("secret"),
            ReminderDatabaseError("password detail"),
            EventAuthenticationRequiredError("secret"),
            EventDatabaseError("event SQL detail"),
        )
        for error in errors:
            with self.subTest(error=type(error).__name__):
                with patch.object(
                    planning_agent.task_service,
                    "get_user_tasks",
                    side_effect=error,
                ), patch.object(
                    planning_agent.reminder_service,
                    "get_user_reminders",
                    return_value=[],
                ), patch.object(
                    planning_agent.event_service,
                    "get_user_events",
                    side_effect=error,
                ):
                    result = planning_agent.dispatch_planning_tool_call(
                        "get_day_plan",
                        {},
                    )
                self.assertFalse(result["ok"])
                text = str(result)
                self.assertNotIn("SQL detail", text)
                self.assertNotIn("password detail", text)
                self.assertNotIn("secret", text)

    def test_no_mutation_service_is_called(self):
        with (
            patch.object(planning_agent.task_service, "get_user_tasks", return_value=[]),
            patch.object(planning_agent.reminder_service, "get_user_reminders", return_value=[]),
            patch.object(planning_agent.task_service, "create_task") as create_task,
            patch.object(planning_agent.task_service, "update_task") as update_task,
            patch.object(planning_agent.task_service, "complete_task") as complete_task,
            patch.object(planning_agent.task_service, "delete_task") as delete_task,
            patch.object(planning_agent.reminder_service, "create_reminder") as create_reminder,
            patch.object(planning_agent.reminder_service, "update_reminder") as update_reminder,
            patch.object(planning_agent.reminder_service, "complete_reminder") as complete_reminder,
            patch.object(planning_agent.reminder_service, "delete_reminder") as delete_reminder,
            patch.object(planning_agent.event_service, "create_event") as create_event,
            patch.object(planning_agent.event_service, "update_event") as update_event,
            patch.object(planning_agent.event_service, "delete_event") as delete_event,
        ):
            result = planning_agent.dispatch_planning_tool_call(
                "get_day_plan",
                {"plan_date": "2026-12-05"},
            )
        self.assertTrue(result["ok"])
        create_task.assert_not_called()
        update_task.assert_not_called()
        complete_task.assert_not_called()
        delete_task.assert_not_called()
        create_reminder.assert_not_called()
        update_reminder.assert_not_called()
        complete_reminder.assert_not_called()
        delete_reminder.assert_not_called()
        create_event.assert_not_called()
        update_event.assert_not_called()
        delete_event.assert_not_called()

    def test_read_only_planning_batch(self):
        calls = [
            types.FunctionCall(name="get_day_plan", args={"plan_date": "2026-12-05"}, id="plan"),
            types.FunctionCall(name="get_user_tasks", args={"status": "Pending"}, id="tasks"),
        ]
        client = Mock()
        client.models.generate_content.side_effect = [
            _tool_call_response(calls),
            SimpleNamespace(
                function_calls=None,
                candidates=[],
                text="Here is your plan.",
            ),
        ]
        with (
            patch.dict(
                "os.environ",
                {"GEMINI_API_KEY": "key", "GEMINI_MODEL": "model"},
            ),
            patch.object(gemini_service, "_get_client", return_value=client),
            patch.object(
                planning_agent.task_service,
                "get_user_tasks",
                return_value=[],
            ) as get_tasks,
            patch.object(
                planning_agent.reminder_service,
                "get_user_reminders",
                return_value=[],
            ) as get_reminders,
            patch.object(
                planning_agent.event_service,
                "get_user_events",
                return_value=[],
            ) as get_events,
        ):
            reply = gemini_service.generate_reply(
                [{"role": "user", "message": "Plan my day"}]
            )
        self.assertEqual(reply, "Here is your plan.")
        self.assertGreaterEqual(get_tasks.call_count, 2)
        get_reminders.assert_called()
        get_events.assert_called_once_with()

    def test_mixed_mutation_planning_batch_rejected_without_side_effects(self):
        calls = [
            types.FunctionCall(name="get_day_plan", args={}, id="plan"),
            types.FunctionCall(
                name="create_reminder",
                args={"title": "Plan", "reminder_at": "2026-12-05T09:00"},
                id="create",
            ),
        ]
        client = Mock()
        client.models.generate_content.return_value = _tool_call_response(calls)
        with (
            patch.dict(
                "os.environ",
                {"GEMINI_API_KEY": "key", "GEMINI_MODEL": "model"},
            ),
            patch.object(gemini_service, "_get_client", return_value=client),
            patch.object(planning_agent.task_service, "get_user_tasks") as get_tasks,
            patch.object(planning_agent.reminder_service, "get_user_reminders") as get_reminders,
            patch.object(planning_agent.reminder_service, "create_reminder") as create_reminder,
        ):
            with self.assertRaises(gemini_service.TaskToolExecutionError):
                gemini_service.generate_reply(
                    [{"role": "user", "message": "Plan and create a reminder"}]
                )
        get_tasks.assert_not_called()
        get_reminders.assert_not_called()
        create_reminder.assert_not_called()


if __name__ == "__main__":
    unittest.main()
