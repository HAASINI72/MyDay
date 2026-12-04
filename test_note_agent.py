import unittest
from datetime import date, datetime, time
from types import SimpleNamespace
from unittest.mock import Mock, patch

from flask import Flask
from google.genai import types

import agents.note_agent as note_agent
import agents.reminder_agent as reminder_agent
import agents.event_agent as event_agent
import routes.chat as chat_routes
import services.gemini_service as gemini_service
from services.note_service import (
    AuthenticationRequiredError,
    NoteDatabaseError,
    NoteNotFoundError,
    NoteValidationError,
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


class NoteAgentTests(unittest.TestCase):
    def test_combined_gemini_declarations_include_note_and_reminder_tools(self):
        combined = (
            gemini_service.TASK_FUNCTION_DECLARATIONS
            + gemini_service.NOTE_FUNCTION_DECLARATIONS
            + gemini_service.REMINDER_FUNCTION_DECLARATIONS
            + gemini_service.PLANNING_FUNCTION_DECLARATIONS
            + gemini_service.EVENT_FUNCTION_DECLARATIONS
        )
        names = {declaration.name for declaration in combined}
        self.assertEqual(len(combined), 25)
        self.assertTrue({
            "create_note",
            "get_user_notes",
            "search_notes",
            "get_note_by_id",
            "update_note",
            "delete_note",
        }.issubset(names))
        self.assertTrue({
            "create_reminder",
            "get_user_reminders",
            "search_reminders",
            "get_reminder_by_id",
            "update_reminder",
            "complete_reminder",
            "delete_reminder",
        }.issubset(names))
        self.assertIn("get_day_plan", names)
        self.assertTrue({
            "create_event",
            "get_user_events",
            "search_events",
            "get_event_by_id",
            "update_event",
            "delete_event",
        }.issubset(names))
        for declaration in combined:
            self.assertNotIn("user_id", declaration.parameters.properties)

    def test_six_function_declarations_have_safe_schemas(self):
        declarations = note_agent.NOTE_FUNCTION_DECLARATIONS
        self.assertEqual(
            {declaration.name for declaration in declarations},
            {
                "create_note",
                "get_user_notes",
                "search_notes",
                "get_note_by_id",
                "update_note",
                "delete_note",
            },
        )
        for declaration in declarations:
            serialized = declaration.model_dump(
                mode="json",
                by_alias=True,
                exclude_none=True,
            )
            self.assertNotIn("user_id", serialized["parameters"]["properties"])

            def check_schema(value):
                if isinstance(value, dict):
                    self.assertNotIn("additional_properties", value)
                    self.assertNotIn("additionalProperties", value)
                    for child in value.values():
                        check_schema(child)
                elif isinstance(value, list):
                    for child in value:
                        check_schema(child)

            check_schema(serialized["parameters"])

    def test_unknown_tool_and_unexpected_arguments_are_rejected(self):
        self.assertEqual(
            note_agent.dispatch_note_tool_call("drop_notes", {}),
            {"ok": False, "error": "That note action is not available."},
        )
        with patch.object(note_agent.note_service, "get_user_notes") as get_notes:
            result = note_agent.dispatch_note_tool_call(
                "get_user_notes",
                {"user_id": 17},
            )

        self.assertFalse(result["ok"])
        get_notes.assert_not_called()

    def test_user_id_is_never_an_accepted_tool_argument(self):
        for name, arguments in (
            ("create_note", {"title": "Title", "user_id": 17}),
            ("get_note_by_id", {"note_id": 5, "user_id": 17}),
            ("update_note", {"note_id": 5, "title": "New", "user_id": 17}),
            ("delete_note", {"note_id": 5, "user_id": 17}),
        ):
            with self.subTest(name=name):
                with self.assertRaises(ValueError):
                    note_agent.validate_note_arguments(name, arguments)

    def test_invalid_note_ids_are_rejected(self):
        for note_id in (0, -1, True, "5", 1.5, None):
            with self.subTest(note_id=note_id):
                with self.assertRaises(ValueError):
                    note_agent.validate_note_arguments(
                        "get_note_by_id",
                        {"note_id": note_id},
                    )

    def test_empty_invalid_and_overlong_titles_are_rejected(self):
        for title in ("", "  ", 12, "x" * 256):
            with self.subTest(title=repr(title)[:20]):
                with self.assertRaises(ValueError):
                    note_agent.validate_note_arguments(
                        "create_note",
                        {"title": title},
                    )

    def test_content_search_and_update_arguments_are_validated(self):
        for content in (None, 42, ["text"]):
            with self.subTest(content=content):
                with self.assertRaises(ValueError):
                    note_agent.validate_note_arguments(
                        "create_note",
                        {"title": "A note", "content": content},
                    )
        for query in ("", "  ", 4, None):
            with self.subTest(query=query):
                with self.assertRaises(ValueError):
                    note_agent.validate_note_arguments(
                        "search_notes",
                        {"query": query},
                    )
        with self.assertRaises(ValueError):
            note_agent.validate_note_arguments(
                "update_note",
                {"note_id": 5},
            )

    def test_create_list_search_and_update_dispatch(self):
        with (
            patch.object(
                note_agent.note_service, "create_note", return_value=31
            ) as create,
            patch.object(
                note_agent.note_service,
                "get_user_notes",
                return_value=[{"id": 31, "title": "A note"}],
            ) as get_notes,
            patch.object(
                note_agent.note_service,
                "search_notes",
                return_value=[{"id": 31, "title": "A note"}],
            ) as search,
            patch.object(
                note_agent.note_service, "update_note", return_value=True
            ) as update,
        ):
            created = note_agent.dispatch_note_tool_call(
                "create_note",
                {"title": "A note"},
            )
            listed = note_agent.dispatch_note_tool_call(
                "get_user_notes",
                {},
            )
            searched = note_agent.dispatch_note_tool_call(
                "search_notes",
                {"query": "  phrase  "},
            )
            updated = note_agent.dispatch_note_tool_call(
                "update_note",
                {"note_id": 31, "content": ""},
            )

        self.assertEqual(created, {"ok": True, "result": 31})
        self.assertEqual(listed["result"], [{"id": 31, "title": "A note"}])
        self.assertEqual(searched["result"], [{"id": 31, "title": "A note"}])
        self.assertEqual(updated, {"ok": True, "result": True})
        create.assert_called_once_with(title="A note", content="")
        get_notes.assert_called_once_with()
        search.assert_called_once_with(query="phrase")
        update.assert_called_once_with(note_id=31, content="")

    def test_retrieve_serializes_date_and_datetime_values(self):
        note = {
            "id": 31,
            "created_at": datetime(2026, 2, 3, 4, 5),
            "updated_at": date(2026, 2, 4),
            "metadata": {"reminder": time(9, 15)},
        }
        with patch.object(
            note_agent.note_service,
            "get_note_by_id",
            return_value=note,
        ) as get_note:
            result = note_agent.dispatch_note_tool_call(
                "get_note_by_id",
                {"note_id": 31},
            )

        self.assertEqual(
            result["result"],
            {
                "id": 31,
                "created_at": "2026-02-03T04:05:00",
                "updated_at": "2026-02-04",
                "metadata": {"reminder": "09:15:00"},
            },
        )
        get_note.assert_called_once_with(note_id=31)

    def test_service_errors_are_safe(self):
        for service_error in (
            AuthenticationRequiredError("session detail"),
            NoteValidationError("validation detail"),
            NoteNotFoundError("ownership detail"),
            NoteDatabaseError("SQL password detail"),
        ):
            with self.subTest(error=type(service_error).__name__):
                with patch.object(
                    note_agent.note_service,
                    "create_note",
                    side_effect=service_error,
                ):
                    result = note_agent.dispatch_note_tool_call(
                        "create_note",
                        {"title": "A note"},
                    )
                self.assertFalse(result["ok"])
                self.assertNotIn(str(service_error), result["error"])
                self.assertNotIn("password", result["error"])

    def test_delete_request_requires_confirmation_and_does_not_delete(self):
        with (
            patch.object(
                note_agent.note_service,
                "get_note_by_id",
                return_value={"id": 31, "title": "A note"},
            ) as get_note,
            patch.object(note_agent.note_service, "delete_note") as delete,
        ):
            with self.assertRaises(
                note_agent.NoteDeletionConfirmationRequired
            ) as raised:
                note_agent.dispatch_note_tool_call(
                    "delete_note",
                    {"note_id": 31},
                )

        self.assertEqual(raised.exception.note_id, 31)
        self.assertEqual(raised.exception.title, "A note")
        get_note.assert_called_once_with(31)
        delete.assert_not_called()

    def test_confirmed_deletion_success_and_failure(self):
        with patch.object(
            note_agent.note_service, "delete_note", return_value=True
        ) as delete:
            result = note_agent.confirm_note_deletion(31)
        self.assertEqual(result, {"ok": True})
        delete.assert_called_once_with(31)

        with patch.object(
            note_agent.note_service,
            "delete_note",
            side_effect=NoteNotFoundError("ownership detail"),
        ) as delete:
            result = note_agent.confirm_note_deletion(31)
        self.assertFalse(result["ok"])
        self.assertNotIn("ownership", result["message"])
        delete.assert_called_once_with(31)

    def test_confirmed_deletion_rejects_invalid_id(self):
        with patch.object(note_agent.note_service, "delete_note") as delete:
            result = note_agent.confirm_note_deletion(True)
        self.assertFalse(result["ok"])
        delete.assert_not_called()

    def test_read_only_note_tool_batch_executes_in_order_with_call_ids(self):
        function_calls = [
            types.FunctionCall(
                name="get_user_notes",
                args={},
                id="read-all",
            ),
            types.FunctionCall(
                name="search_notes",
                args={"query": "plan"},
                id="search-plan",
            ),
        ]
        client = Mock()
        client.models.generate_content.side_effect = [
            _tool_call_response(function_calls),
            SimpleNamespace(
                function_calls=None,
                candidates=[],
                text="Here are the matching notes.",
            ),
        ]

        with (
            patch.dict(
                "os.environ",
                {"GEMINI_API_KEY": "test-key", "GEMINI_MODEL": "test-model"},
            ),
            patch.object(gemini_service, "_get_client", return_value=client),
            patch.object(
                note_agent.note_service,
                "get_user_notes",
                return_value=[{"id": 31, "title": "Plan"}],
            ) as get_notes,
            patch.object(
                note_agent.note_service,
                "search_notes",
                return_value=[{"id": 31, "title": "Plan"}],
            ) as search,
        ):
            reply = gemini_service.generate_reply(
                [{"role": "user", "message": "Show my notes about plans"}]
            )

        self.assertEqual(reply, "Here are the matching notes.")
        get_notes.assert_called_once_with()
        search.assert_called_once_with(query="plan")
        sent_contents = client.models.generate_content.call_args_list[1].kwargs[
            "contents"
        ]
        response_parts = sent_contents[-1].parts
        self.assertEqual(
            [part.function_response.name for part in response_parts],
            ["get_user_notes", "search_notes"],
        )
        self.assertEqual(
            [part.function_response.id for part in response_parts],
            ["read-all", "search-plan"],
        )

    def test_unsafe_or_invalid_batches_are_rejected_before_dispatch(self):
        batches = (
            [
                types.FunctionCall(
                    name="create_note",
                    args={"title": "A note"},
                    id="create",
                ),
                types.FunctionCall(
                    name="get_user_notes",
                    args={},
                    id="list",
                ),
            ],
            [
                types.FunctionCall(
                    name="get_user_notes",
                    args={},
                    id="list",
                ),
                types.FunctionCall(
                    name="update_note",
                    args={"note_id": 31, "title": "Updated"},
                    id="update",
                ),
            ],
            [
                types.FunctionCall(
                    name="create_note",
                    args={"title": "A note"},
                    id="create",
                ),
                types.FunctionCall(
                    name="update_note",
                    args={"note_id": 31, "title": "Updated"},
                    id="update",
                ),
            ],
            [
                types.FunctionCall(
                    name="create_note",
                    args={"title": "A note"},
                    id="create",
                ),
                types.FunctionCall(
                    name="get_user_notes",
                    args={"user_id": 17},
                    id="invalid",
                ),
            ],
            [
                types.FunctionCall(
                    name="get_user_notes",
                    args={},
                    id="list",
                ),
                types.FunctionCall(
                    name="unknown_note_tool",
                    args={},
                    id="unknown",
                ),
            ],
        )
        for function_calls in batches:
            with self.subTest(names=[call.name for call in function_calls]):
                client = Mock()
                client.models.generate_content.return_value = (
                    _tool_call_response(function_calls)
                )
                with (
                    patch.dict(
                        "os.environ",
                        {
                            "GEMINI_API_KEY": "test-key",
                            "GEMINI_MODEL": "test-model",
                        },
                    ),
                    patch.object(
                        gemini_service,
                        "_get_client",
                        return_value=client,
                    ),
                    patch.object(
                        note_agent.note_service, "create_note"
                    ) as create,
                    patch.object(
                        note_agent.note_service, "get_user_notes"
                    ) as get_notes,
                    patch.object(
                        note_agent.note_service, "update_note"
                    ) as update,
                ):
                    with self.assertRaises(
                        gemini_service.TaskToolExecutionError
                    ):
                        gemini_service.generate_reply(
                            [{"role": "user", "message": "Do these note actions"}]
                        )

                create.assert_not_called()
                get_notes.assert_not_called()
                update.assert_not_called()


class NoteDeletionChatTests(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__)
        self.app.config["SECRET_KEY"] = "test-secret"
        self.app.register_blueprint(chat_routes.chat_bp)
        self.client = self.app.test_client()
        with self.client.session_transaction() as client_session:
            client_session["user_id"] = 17

    def _post_chat(self, message):
        with (
            patch.object(
                chat_routes,
                "_load_history_and_save_user_message",
                return_value=[],
            ),
            patch.object(chat_routes, "_save_assistant_message"),
        ):
            return self.client.post("/api/chat", json={"message": message})

    def test_note_delete_request_stores_authenticated_session_state(self):
        confirmation = note_agent.NoteDeletionConfirmationRequired(
            31,
            "Meeting notes",
        )
        with patch.object(
            chat_routes,
            "generate_reply",
            side_effect=confirmation,
        ) as generate:
            response = self._post_chat("Delete my meeting notes")

        self.assertEqual(response.status_code, 200)
        self.assertIn("confirm delete note 31", response.json["response"])
        generate.assert_called_once()
        with self.client.session_transaction() as client_session:
            self.assertEqual(
                client_session[chat_routes.PENDING_NOTE_DELETE_SESSION_KEY],
                {"note_id": 31, "title": "Meeting notes"},
            )
            self.assertNotIn(
                chat_routes.PENDING_DELETE_SESSION_KEY,
                client_session,
            )

    def test_exact_confirmation_calls_note_agent_and_clears_state(self):
        with self.client.session_transaction() as client_session:
            client_session[chat_routes.PENDING_NOTE_DELETE_SESSION_KEY] = {
                "note_id": 31,
                "title": "Meeting notes",
            }
        with (
            patch.object(
                chat_routes,
                "confirm_note_deletion",
                return_value={"ok": True},
            ) as confirm,
            patch.object(chat_routes, "generate_reply") as generate,
        ):
            response = self._post_chat("confirm delete note 31")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json["response"],
            "Deleted note “Meeting notes”.",
        )
        confirm.assert_called_once_with(31)
        generate.assert_not_called()
        with self.client.session_transaction() as client_session:
            self.assertNotIn(
                chat_routes.PENDING_NOTE_DELETE_SESSION_KEY,
                client_session,
            )

    def test_confirmation_failure_is_not_reported_as_success(self):
        with self.client.session_transaction() as client_session:
            client_session[chat_routes.PENDING_NOTE_DELETE_SESSION_KEY] = {
                "note_id": 31,
                "title": "Meeting notes",
            }
        with patch.object(
            chat_routes,
            "confirm_note_deletion",
            return_value={
                "ok": False,
                "message": "That note could not be found or is unavailable.",
            },
        ):
            response = self._post_chat("confirm delete note 31")

        self.assertEqual(response.status_code, 200)
        self.assertIn("could not be found", response.json["response"])
        self.assertNotIn("Deleted note", response.json["response"])

    def test_cancel_clears_note_confirmation_without_calling_gemini(self):
        with self.client.session_transaction() as client_session:
            client_session[chat_routes.PENDING_NOTE_DELETE_SESSION_KEY] = {
                "note_id": 31,
                "title": "Meeting notes",
            }
        with (
            patch.object(chat_routes, "confirm_note_deletion") as confirm,
            patch.object(chat_routes, "generate_reply") as generate,
        ):
            response = self._post_chat("cancel")

        self.assertIn("cancelled", response.json["response"])
        confirm.assert_not_called()
        generate.assert_not_called()
        with self.client.session_transaction() as client_session:
            self.assertNotIn(
                chat_routes.PENDING_NOTE_DELETE_SESSION_KEY,
                client_session,
            )

    def test_unrelated_message_cannot_replace_pending_task_deletion(self):
        pending_task = {"task_id": 22, "title": "Pay rent"}
        with self.client.session_transaction() as client_session:
            client_session[chat_routes.PENDING_DELETE_SESSION_KEY] = pending_task
        with (
            patch.object(chat_routes, "generate_reply") as generate,
            patch.object(chat_routes, "confirm_note_deletion") as confirm,
        ):
            response = self._post_chat("Delete my notes instead")

        self.assertIn("confirm delete 22", response.json["response"])
        generate.assert_not_called()
        confirm.assert_not_called()
        with self.client.session_transaction() as client_session:
            self.assertEqual(
                client_session[chat_routes.PENDING_DELETE_SESSION_KEY],
                pending_task,
            )
            self.assertNotIn(
                chat_routes.PENDING_NOTE_DELETE_SESSION_KEY,
                client_session,
            )

    def test_pending_note_deletion_rejects_unrelated_confirmation_attempt(self):
        pending_note = {"note_id": 31, "title": "Meeting notes"}
        with self.client.session_transaction() as client_session:
            client_session[chat_routes.PENDING_NOTE_DELETE_SESSION_KEY] = (
                pending_note
            )
        with (
            patch.object(chat_routes, "generate_reply") as generate,
            patch.object(chat_routes, "confirm_note_deletion") as confirm,
        ):
            response = self._post_chat("confirm delete 31")

        self.assertIn("confirm delete note 31", response.json["response"])
        generate.assert_not_called()
        confirm.assert_not_called()
        with self.client.session_transaction() as client_session:
            self.assertEqual(
                client_session[chat_routes.PENDING_NOTE_DELETE_SESSION_KEY],
                pending_note,
            )


if __name__ == "__main__":
    unittest.main()
