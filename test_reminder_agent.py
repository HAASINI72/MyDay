import unittest
from datetime import date, datetime, time, timezone
from types import SimpleNamespace
from unittest.mock import Mock, patch

from flask import Flask
from google.genai import types

import agents.reminder_agent as reminder_agent
import routes.chat as chat_routes
import services.gemini_service as gemini_service
from services.reminder_service import (
    AuthenticationRequiredError,
    ReminderDatabaseError,
    ReminderNotFoundError,
    ReminderValidationError,
)


def _tool_call_response(function_calls):
    model_content = types.Content(
        role="model",
        parts=[
            types.Part.from_function_call(
                name=function_call.name,
                args=function_call.args,
            )
            for function_call in function_calls
        ],
    )
    return SimpleNamespace(
        function_calls=function_calls,
        candidates=[SimpleNamespace(content=model_content)],
        text=None,
    )


class ReminderAgentTests(unittest.TestCase):
    def test_exactly_seven_declarations_and_names(self):
        declarations = reminder_agent.REMINDER_FUNCTION_DECLARATIONS
        self.assertEqual(
            {declaration.name for declaration in declarations},
            {
                "create_reminder",
                "get_user_reminders",
                "search_reminders",
                "get_reminder_by_id",
                "update_reminder",
                "complete_reminder",
                "delete_reminder",
            },
        )
        self.assertEqual(len(declarations), 7)
        for declaration in declarations:
            declaration_json = declaration.model_dump(
                mode="json",
                by_alias=True,
                exclude_none=True,
            )
            self.assertNotIn("user_id", declaration.parameters.properties)
            self.assertNotIn("additional_properties", str(declaration_json))
            self.assertNotIn("additionalProperties", str(declaration_json))

    def test_invalid_arguments_are_rejected(self):
        invalid_cases = (
            ("create_reminder", {"title": "", "reminder_at": "2026-12-05T09:00"}),
            ("create_reminder", {"title": "x" * 256, "reminder_at": "2026-12-05T09:00"}),
            ("create_reminder", {"title": "Valid", "reminder_at": "bad"}),
            ("create_reminder", {"title": "Valid", "reminder_at": "2026-12-05T09:00+02:00"}),
            ("create_reminder", {"title": "Valid", "reminder_at": "2026-12-05T09:00", "user_id": 1}),
            ("get_reminder_by_id", {"reminder_id": 0}),
            ("get_reminder_by_id", {"reminder_id": True}),
            ("update_reminder", {"reminder_id": 1}),
            ("update_reminder", {"reminder_id": 1, "status": "Unknown"}),
            ("update_reminder", {"reminder_id": 1, "description": 42}),
            ("search_reminders", {"query": " "}),
            ("complete_reminder", {"reminder_id": -1}),
            ("delete_reminder", {"reminder_id": "1"}),
            ("unknown_reminder", {}),
        )
        for name, arguments in invalid_cases:
            with self.subTest(name=name, arguments=arguments):
                with self.assertRaises(ValueError):
                    reminder_agent.validate_reminder_arguments(name, arguments)

    def test_valid_create_and_update_arguments(self):
        created = reminder_agent.validate_reminder_arguments(
            "create_reminder",
            {
                "title": "  Meeting  ",
                "description": None,
                "reminder_at": "2026-12-05T09:30",
            },
        )
        self.assertEqual(created["description"], None)
        self.assertEqual(created["reminder_at"], datetime(2026, 12, 5, 9, 30))

        updated = reminder_agent.validate_reminder_arguments(
            "update_reminder",
            {
                "reminder_id": 12,
                "title": "Updated",
                "description": "",
                "reminder_at": "2026-12-06T10:15:30",
            },
        )
        self.assertEqual(updated["reminder_id"], 12)
        self.assertEqual(updated["reminder_at"], datetime(2026, 12, 6, 10, 15, 30))

    def test_timezone_aware_datetime_is_rejected(self):
        for value in (
            "2026-12-05T09:30:00+02:00",
            "2026-12-05 09:30:00Z",
        ):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    reminder_agent.validate_reminder_arguments(
                        "create_reminder",
                        {"title": "Meeting", "reminder_at": value},
                    )

    def test_all_dispatch_operations_use_reminder_service(self):
        reminder_at = datetime(2026, 12, 5, 9, 30)
        reminders = [{"id": 12, "title": "Meeting"}]
        with (
            patch.object(reminder_agent.reminder_service, "create_reminder", return_value=12) as create,
            patch.object(reminder_agent.reminder_service, "get_user_reminders", return_value=reminders) as get_all,
            patch.object(reminder_agent.reminder_service, "search_reminders", return_value=reminders) as search,
            patch.object(reminder_agent.reminder_service, "get_reminder_by_id", return_value=reminders[0]) as get_one,
            patch.object(reminder_agent.reminder_service, "update_reminder", return_value=True) as update,
            patch.object(reminder_agent.reminder_service, "complete_reminder", return_value=True) as complete,
        ):
            self.assertTrue(reminder_agent.dispatch_reminder_tool_call(
                "create_reminder",
                {"title": "Meeting", "description": None, "reminder_at": "2026-12-05T09:30:00"},
            )["ok"])
            self.assertTrue(reminder_agent.dispatch_reminder_tool_call("get_user_reminders", {})["ok"])
            self.assertTrue(reminder_agent.dispatch_reminder_tool_call("search_reminders", {"query": "Meet"})["ok"])
            self.assertTrue(reminder_agent.dispatch_reminder_tool_call("get_reminder_by_id", {"reminder_id": 12})["ok"])
            self.assertTrue(reminder_agent.dispatch_reminder_tool_call(
                "update_reminder",
                {"reminder_id": 12, "title": "Updated", "reminder_at": "2026-12-06T10:00:00"},
            )["ok"])
            self.assertTrue(reminder_agent.dispatch_reminder_tool_call("complete_reminder", {"reminder_id": 12})["ok"])

        create.assert_called_once_with(
            title="Meeting",
            description=None,
            reminder_at=reminder_at,
        )
        get_all.assert_called_once_with()
        search.assert_called_once_with(query="Meet")
        get_one.assert_called_once_with(reminder_id=12)
        update.assert_called_once_with(
            reminder_id=12,
            title="Updated",
            reminder_at=datetime(2026, 12, 6, 10),
        )
        complete.assert_called_once_with(reminder_id=12)

    def test_datetime_serialization(self):
        reminder = {
            "id": 12,
            "reminder_at": datetime(2026, 12, 5, 9, 30),
            "created_at": date(2026, 12, 4),
            "metadata": {"time": time(9, 30)},
            "timezone": timezone.utc,
        }
        with patch.object(
            reminder_agent.reminder_service,
            "get_reminder_by_id",
            return_value=reminder,
        ):
            result = reminder_agent.dispatch_reminder_tool_call(
                "get_reminder_by_id",
                {"reminder_id": 12},
            )
        self.assertEqual(result["result"]["reminder_at"], "2026-12-05T09:30:00")
        self.assertEqual(result["result"]["created_at"], "2026-12-04")
        self.assertEqual(result["result"]["metadata"]["time"], "09:30:00")

    def test_service_errors_are_safe(self):
        cases = (
            AuthenticationRequiredError("session detail"),
            ReminderValidationError("validation detail"),
            ReminderNotFoundError("ownership detail"),
            ReminderDatabaseError("SQL credential detail"),
        )
        for error in cases:
            with self.subTest(error=type(error).__name__):
                with patch.object(
                    reminder_agent.reminder_service,
                    "get_user_reminders",
                    side_effect=error,
                ):
                    result = reminder_agent.dispatch_reminder_tool_call(
                        "get_user_reminders",
                        {},
                    )
                self.assertFalse(result["ok"])
                for detail in ("session detail", "validation detail", "ownership detail", "SQL credential detail"):
                    self.assertNotIn(detail, result["error"])

    def test_delete_requires_confirmation_and_does_not_delete(self):
        with (
            patch.object(
                reminder_agent.reminder_service,
                "get_reminder_by_id",
                return_value={"id": 12, "title": "Meeting"},
            ) as get,
            patch.object(
                reminder_agent.reminder_service,
                "delete_reminder",
            ) as delete,
        ):
            with self.assertRaises(
                reminder_agent.ReminderDeletionConfirmationRequired
            ) as raised:
                reminder_agent.dispatch_reminder_tool_call(
                    "delete_reminder",
                    {"reminder_id": 12},
                )
        self.assertEqual(raised.exception.reminder_id, 12)
        get.assert_called_once_with(12)
        delete.assert_not_called()

    def test_confirm_deletion_rechecks_ownership(self):
        with patch.object(
            reminder_agent.reminder_service,
            "delete_reminder",
            return_value=True,
        ) as delete:
            result = reminder_agent.confirm_reminder_deletion(12)
        self.assertEqual(result, {"ok": True})
        delete.assert_called_once_with(12)

        with patch.object(
            reminder_agent.reminder_service,
            "delete_reminder",
            side_effect=ReminderNotFoundError("ownership detail"),
        ):
            result = reminder_agent.confirm_reminder_deletion(12)
        self.assertFalse(result["ok"])
        self.assertNotIn("ownership detail", result["message"])

    def test_read_only_reminder_batch_is_safe(self):
        calls = [
            types.FunctionCall(name="get_user_reminders", args={}, id="all"),
            types.FunctionCall(name="search_reminders", args={"query": "meeting"}, id="search"),
        ]
        client = Mock()
        client.models.generate_content.side_effect = [
            _tool_call_response(calls),
            SimpleNamespace(function_calls=None, candidates=[], text="Here are the reminders."),
        ]
        with (
            patch.dict("os.environ", {"GEMINI_API_KEY": "key", "GEMINI_MODEL": "model"}),
            patch.object(gemini_service, "_get_client", return_value=client),
            patch.object(reminder_agent.reminder_service, "get_user_reminders", return_value=[{"id": 12}]) as get_all,
            patch.object(reminder_agent.reminder_service, "search_reminders", return_value=[{"id": 12}]) as search,
        ):
            reply = gemini_service.generate_reply([{"role": "user", "message": "Show reminders"}])

        self.assertEqual(reply, "Here are the reminders.")
        get_all.assert_called_once_with()
        search.assert_called_once_with(query="meeting")
        parts = client.models.generate_content.call_args_list[1].kwargs["contents"][-1].parts
        self.assertEqual([part.function_response.name for part in parts], ["get_user_reminders", "search_reminders"])
        self.assertEqual([part.function_response.id for part in parts], ["all", "search"])

    def test_mutation_and_mixed_batches_execute_zero_services(self):
        batches = (
            [
                types.FunctionCall(name="get_user_reminders", args={}, id="all"),
                types.FunctionCall(name="create_reminder", args={"title": "Plan", "reminder_at": "2026-12-05T09:00"}, id="create"),
            ],
            [
                types.FunctionCall(name="update_reminder", args={"reminder_id": 12, "title": "Updated"}, id="update"),
                types.FunctionCall(name="complete_reminder", args={"reminder_id": 12}, id="complete"),
            ],
            [
                types.FunctionCall(name="delete_reminder", args={"reminder_id": 12}, id="delete"),
                types.FunctionCall(name="get_user_reminders", args={}, id="all"),
            ],
            [
                types.FunctionCall(name="unknown_reminder", args={}, id="unknown"),
                types.FunctionCall(name="get_user_reminders", args={}, id="all"),
            ],
        )
        for calls in batches:
            with self.subTest(names=[call.name for call in calls]):
                client = Mock()
                client.models.generate_content.return_value = _tool_call_response(calls)
                with (
                    patch.dict("os.environ", {"GEMINI_API_KEY": "key", "GEMINI_MODEL": "model"}),
                    patch.object(gemini_service, "_get_client", return_value=client),
                    patch.object(reminder_agent.reminder_service, "get_user_reminders") as get_all,
                    patch.object(reminder_agent.reminder_service, "create_reminder") as create,
                    patch.object(reminder_agent.reminder_service, "update_reminder") as update,
                    patch.object(reminder_agent.reminder_service, "complete_reminder") as complete,
                    patch.object(reminder_agent.reminder_service, "delete_reminder") as delete,
                ):
                    with self.assertRaises(gemini_service.TaskToolExecutionError):
                        gemini_service.generate_reply([{"role": "user", "message": "Do reminder actions"}])
                get_all.assert_not_called()
                create.assert_not_called()
                update.assert_not_called()
                complete.assert_not_called()
                delete.assert_not_called()

    def test_unauthenticated_dispatch_service_rejection(self):
        with patch.object(
            reminder_agent.reminder_service,
            "get_user_reminders",
            side_effect=AuthenticationRequiredError("session detail"),
        ):
            result = reminder_agent.dispatch_reminder_tool_call(
                "get_user_reminders",
                {},
            )
        self.assertFalse(result["ok"])
        self.assertIn("sign in", result["error"])


class ReminderDeletionChatTests(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__)
        self.app.config["SECRET_KEY"] = "test-secret"
        self.app.register_blueprint(chat_routes.chat_bp)
        self.client = self.app.test_client()
        with self.client.session_transaction() as client_session:
            client_session["user_id"] = 17

    def _post_chat(self, message):
        with (
            patch.object(chat_routes, "_load_history_and_save_user_message", return_value=[]),
            patch.object(chat_routes, "_save_assistant_message"),
        ):
            return self.client.post("/api/chat", json={"message": message})

    def test_pending_state_and_exact_confirmation(self):
        confirmation = reminder_agent.ReminderDeletionConfirmationRequired(
            12,
            "Meeting",
        )
        with patch.object(chat_routes, "generate_reply", side_effect=confirmation):
            response = self._post_chat("Delete the meeting reminder")
        self.assertIn("confirm delete reminder 12", response.json["response"])
        with self.client.session_transaction() as client_session:
            self.assertEqual(
                client_session[chat_routes.PENDING_REMINDER_DELETE_SESSION_KEY],
                {"reminder_id": 12, "title": "Meeting"},
            )

        with (
            patch.object(chat_routes, "confirm_reminder_deletion", return_value={"ok": True}) as confirm,
            patch.object(chat_routes, "generate_reply") as generate,
        ):
            response = self._post_chat("confirm delete reminder 12")
        self.assertIn("Deleted reminder", response.json["response"])
        confirm.assert_called_once_with(12)
        generate.assert_not_called()

    def test_pending_reminder_cannot_be_overwritten_or_bypassed(self):
        with self.client.session_transaction() as client_session:
            client_session[chat_routes.PENDING_REMINDER_DELETE_SESSION_KEY] = {
                "reminder_id": 12,
                "title": "Meeting",
            }
        with patch.object(chat_routes, "generate_reply") as generate:
            response = self._post_chat("confirm delete 12")
        self.assertIn("confirm delete reminder 12", response.json["response"])
        generate.assert_not_called()
        with self.client.session_transaction() as client_session:
            self.assertEqual(
                client_session[chat_routes.PENDING_REMINDER_DELETE_SESSION_KEY],
                {"reminder_id": 12, "title": "Meeting"},
            )

    def test_cancel_clears_reminder_pending_state(self):
        with self.client.session_transaction() as client_session:
            client_session[chat_routes.PENDING_REMINDER_DELETE_SESSION_KEY] = {
                "reminder_id": 12,
                "title": "Meeting",
            }
        with patch.object(chat_routes, "generate_reply") as generate:
            response = self._post_chat("cancel")
        self.assertIn("cancelled", response.json["response"])
        generate.assert_not_called()
        with self.client.session_transaction() as client_session:
            self.assertNotIn(
                chat_routes.PENDING_REMINDER_DELETE_SESSION_KEY,
                client_session,
            )


if __name__ == "__main__":
    unittest.main()
