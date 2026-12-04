import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import Mock, patch

from flask import Flask
from google.genai import types

import agents.event_agent as event_agent
import routes.chat as chat_routes
import services.gemini_service as gemini_service
from services.event_service import (
    AuthenticationRequiredError,
    EventDatabaseError,
    EventNotFoundError,
    EventValidationError,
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


class EventAgentTests(unittest.TestCase):
    def test_exactly_six_declarations(self):
        declarations = event_agent.EVENT_FUNCTION_DECLARATIONS
        self.assertEqual(len(declarations), 6)
        self.assertEqual(
            {item.name for item in declarations},
            {
                "create_event",
                "get_user_events",
                "search_events",
                "get_event_by_id",
                "update_event",
                "delete_event",
            },
        )
        for declaration in declarations:
            self.assertNotIn("user_id", declaration.parameters.properties)
            self.assertNotIn(
                "additional_properties",
                declaration.model_dump(mode="json", exclude_none=True),
            )

    def test_invalid_arguments_are_rejected(self):
        invalid = (
            ("create_event", {"title": "", "start_time": "2026-12-05T09:00"}),
            ("create_event", {"title": "Class", "start_time": "bad"}),
            ("create_event", {"title": "Class", "start_time": "2026-12-05T09:00+02:00"}),
            ("create_event", {"title": "Class", "start_time": "2026-12-05T11:00", "end_time": "2026-12-05T10:00"}),
            ("create_event", {"title": "Class", "start_time": "2026-12-05T09:00", "user_id": 1}),
            ("get_event_by_id", {"event_id": 0}),
            ("get_event_by_id", {"event_id": True}),
            ("search_events", {"query": " "}),
            ("update_event", {"event_id": 1}),
            ("update_event", {"event_id": 1, "unexpected": "value"}),
            ("delete_event", {"event_id": "1"}),
            ("unknown_event", {}),
        )
        for name, arguments in invalid:
            with self.subTest(name=name):
                with self.assertRaises(ValueError):
                    event_agent.validate_event_arguments(name, arguments)

    def test_valid_create_update_and_retrieve_dispatch(self):
        start = datetime(2026, 12, 5, 9)
        end = datetime(2026, 12, 5, 10)
        events = [{"id": 8, "title": "Class"}]
        with (
            patch.object(event_agent.event_service, "create_event", return_value=8) as create,
            patch.object(event_agent.event_service, "get_user_events", return_value=events) as get_all,
            patch.object(event_agent.event_service, "search_events", return_value=events) as search,
            patch.object(event_agent.event_service, "get_event_by_id", return_value=events[0]) as get_one,
            patch.object(event_agent.event_service, "update_event", return_value=True) as update,
        ):
            created = event_agent.dispatch_event_tool_call(
                "create_event",
                {
                    "title": "Class",
                    "description": "Review",
                    "start_time": "2026-12-05T09:00",
                    "end_time": "2026-12-05T10:00",
                },
            )
            listed = event_agent.dispatch_event_tool_call("get_user_events", {})
            searched = event_agent.dispatch_event_tool_call(
                "search_events",
                {"query": "class"},
            )
            retrieved = event_agent.dispatch_event_tool_call(
                "get_event_by_id",
                {"event_id": 8},
            )
            updated = event_agent.dispatch_event_tool_call(
                "update_event",
                {"event_id": 8, "description": None, "start_time": "2026-12-05T09:00"},
            )

        self.assertTrue(created["ok"])
        self.assertTrue(listed["ok"])
        self.assertTrue(searched["ok"])
        self.assertTrue(retrieved["ok"])
        self.assertTrue(updated["ok"])
        create.assert_called_once_with(
            title="Class",
            description="Review",
            start_time=start,
            end_time=end,
        )
        get_all.assert_called_once_with()
        search.assert_called_once_with(query="class")
        get_one.assert_called_once_with(event_id=8)
        update.assert_called_once_with(
            event_id=8,
            description=None,
            start_time=start,
        )

    def test_datetime_serialization(self):
        event = {
            "id": 8,
            "start_time": datetime(2026, 12, 5, 9),
            "end_time": datetime(2026, 12, 5, 10),
        }
        with patch.object(
            event_agent.event_service,
            "get_event_by_id",
            return_value=event,
        ):
            result = event_agent.dispatch_event_tool_call(
                "get_event_by_id",
                {"event_id": 8},
            )
        self.assertEqual(
            result["result"]["start_time"],
            "2026-12-05T09:00:00",
        )
        self.assertEqual(
            result["result"]["end_time"],
            "2026-12-05T10:00:00",
        )

    def test_service_errors_are_safe(self):
        errors = (
            AuthenticationRequiredError("session detail"),
            EventValidationError("validation detail"),
            EventNotFoundError("ownership detail"),
            EventDatabaseError("SQL credential detail"),
        )
        for error in errors:
            with self.subTest(error=type(error).__name__):
                with patch.object(
                    event_agent.event_service,
                    "get_user_events",
                    side_effect=error,
                ):
                    result = event_agent.dispatch_event_tool_call(
                        "get_user_events",
                        {},
                    )
                self.assertFalse(result["ok"])
                text = str(result)
                for detail in (
                    "session detail",
                    "validation detail",
                    "ownership detail",
                    "SQL credential detail",
                ):
                    self.assertNotIn(detail, text)

    def test_delete_requires_confirmation_and_does_not_delete(self):
        with (
            patch.object(
                event_agent.event_service,
                "get_event_by_id",
                return_value={"id": 8, "title": "Class"},
            ) as get,
            patch.object(event_agent.event_service, "delete_event") as delete,
        ):
            with self.assertRaises(
                event_agent.EventDeletionConfirmationRequired
            ) as raised:
                event_agent.dispatch_event_tool_call(
                    "delete_event",
                    {"event_id": 8},
                )
        self.assertEqual(raised.exception.event_id, 8)
        get.assert_called_once_with(8)
        delete.assert_not_called()

    def test_confirmed_delete_rechecks_ownership(self):
        with patch.object(
            event_agent.event_service,
            "delete_event",
            return_value=True,
        ) as delete:
            result = event_agent.confirm_event_deletion(8)
        self.assertEqual(result, {"ok": True})
        delete.assert_called_once_with(8)

        with patch.object(
            event_agent.event_service,
            "delete_event",
            side_effect=EventNotFoundError("ownership detail"),
        ):
            result = event_agent.confirm_event_deletion(8)
        self.assertFalse(result["ok"])
        self.assertNotIn("ownership detail", result["message"])

    def test_safe_read_only_batch(self):
        calls = [
            types.FunctionCall(name="get_user_events", args={}, id="all"),
            types.FunctionCall(name="search_events", args={"query": "class"}, id="search"),
        ]
        client = Mock()
        client.models.generate_content.side_effect = [
            _tool_call_response(calls),
            SimpleNamespace(function_calls=None, candidates=[], text="Here are the events."),
        ]
        with (
            patch.dict("os.environ", {"GEMINI_API_KEY": "key", "GEMINI_MODEL": "model"}),
            patch.object(gemini_service, "_get_client", return_value=client),
            patch.object(event_agent.event_service, "get_user_events", return_value=[{"id": 8}]) as get_all,
            patch.object(event_agent.event_service, "search_events", return_value=[{"id": 8}]) as search,
        ):
            reply = gemini_service.generate_reply(
                [{"role": "user", "message": "Show my events"}]
            )
        self.assertEqual(reply, "Here are the events.")
        get_all.assert_called_once_with()
        search.assert_called_once_with(query="class")

    def test_mixed_and_mutation_batches_execute_no_service_calls(self):
        batches = (
            [
                types.FunctionCall(name="get_user_events", args={}, id="all"),
                types.FunctionCall(
                    name="create_event",
                    args={
                        "title": "Class",
                        "start_time": "2026-12-05T09:00",
                    },
                    id="create",
                ),
            ],
            [
                types.FunctionCall(
                    name="update_event",
                    args={"event_id": 8, "title": "Updated"},
                    id="update",
                ),
                types.FunctionCall(
                    name="delete_event",
                    args={"event_id": 8},
                    id="delete",
                ),
            ],
        )
        for calls in batches:
            with self.subTest(names=[call.name for call in calls]):
                client = Mock()
                client.models.generate_content.return_value = _tool_call_response(calls)
                with (
                    patch.dict("os.environ", {"GEMINI_API_KEY": "key", "GEMINI_MODEL": "model"}),
                    patch.object(gemini_service, "_get_client", return_value=client),
                    patch.object(event_agent.event_service, "get_user_events") as get_all,
                    patch.object(event_agent.event_service, "create_event") as create,
                    patch.object(event_agent.event_service, "update_event") as update,
                    patch.object(event_agent.event_service, "delete_event") as delete,
                ):
                    with self.assertRaises(gemini_service.TaskToolExecutionError):
                        gemini_service.generate_reply(
                            [{"role": "user", "message": "Change events"}]
                        )
                get_all.assert_not_called()
                create.assert_not_called()
                update.assert_not_called()
                delete.assert_not_called()


class EventDeletionChatTests(unittest.TestCase):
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

    def test_event_confirmation_and_cancel(self):
        confirmation = event_agent.EventDeletionConfirmationRequired(
            8,
            "Class",
        )
        with patch.object(chat_routes, "generate_reply", side_effect=confirmation):
            response = self._post_chat("Delete class")
        self.assertIn("confirm delete event 8", response.json["response"])
        with self.client.session_transaction() as client_session:
            self.assertEqual(
                client_session[chat_routes.PENDING_EVENT_DELETE_SESSION_KEY],
                {"event_id": 8, "title": "Class"},
            )

        with (
            patch.object(chat_routes, "confirm_event_deletion", return_value={"ok": True}) as confirm,
            patch.object(chat_routes, "generate_reply") as generate,
        ):
            response = self._post_chat("confirm delete event 8")
        self.assertIn("Deleted event", response.json["response"])
        confirm.assert_called_once_with(8)
        generate.assert_not_called()

        with self.client.session_transaction() as client_session:
            client_session[chat_routes.PENDING_EVENT_DELETE_SESSION_KEY] = {
                "event_id": 9,
                "title": "Exam",
            }
        with patch.object(chat_routes, "generate_reply") as generate:
            response = self._post_chat("cancel")
        self.assertIn("cancelled", response.json["response"])
        generate.assert_not_called()


if __name__ == "__main__":
    unittest.main()
