import unittest
from datetime import date, datetime, time
from types import SimpleNamespace
from unittest.mock import Mock, patch

from flask import Flask
from google.genai import types

import agents.task_agent as task_agent
import routes.chat as chat_routes
import services.gemini_service as gemini_service


class TaskAgentTests(unittest.TestCase):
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
            return self.client.post(
                "/api/chat",
                json={"message": message},
            )

    def test_chat_api_still_requires_authentication(self):
        response = self.app.test_client().post(
            "/api/chat",
            json={"message": "Show my tasks"},
        )

        self.assertEqual(response.status_code, 401)

    def test_tool_declarations_exclude_user_id(self):
        names = {declaration.name for declaration in task_agent.TASK_FUNCTION_DECLARATIONS}
        self.assertEqual(
            names,
            {
                "create_task",
                "get_user_tasks",
                "update_task",
                "complete_task",
                "delete_task",
            },
        )
        for declaration in task_agent.TASK_FUNCTION_DECLARATIONS:
            self.assertNotIn("user_id", declaration.parameters.properties)

    def test_function_declarations_serialize_without_unsupported_schema_fields(self):
        declarations = [
            declaration.model_dump(
                mode="json",
                by_alias=True,
                exclude_none=True,
            )
            for declaration in task_agent.TASK_FUNCTION_DECLARATIONS
        ]
        self.assertEqual(
            {declaration["name"] for declaration in declarations},
            {
                "create_task",
                "get_user_tasks",
                "update_task",
                "complete_task",
                "delete_task",
            },
        )

        def assert_supported_schema_fields(value):
            if isinstance(value, dict):
                self.assertNotIn("additional_properties", value)
                self.assertNotIn("additionalProperties", value)
                for nested_value in value.values():
                    assert_supported_schema_fields(nested_value)
            elif isinstance(value, list):
                for nested_value in value:
                    assert_supported_schema_fields(nested_value)

        for declaration in declarations:
            self.assertIsInstance(declaration["parameters"], dict)
            self.assertEqual(declaration["parameters"]["type"], "OBJECT")
            assert_supported_schema_fields(declaration["parameters"])

    def test_valid_task_creation(self):
        with patch.object(
            task_agent.task_service, "create_task", return_value=21
        ) as create:
            result = task_agent.dispatch_tool_call(
                "create_task",
                {"title": "Plan the day"},
            )

        self.assertEqual(result, {"ok": True, "result": 21})
        create.assert_called_once_with(
            title="Plan the day",
            description=None,
            priority="Medium",
            due_date=None,
            due_time=None,
        )

    def test_task_listing_with_filters_and_json_dates(self):
        tasks = [
            {
                "id": 21,
                "due_date": date(2026, 12, 4),
                "due_time": time(9, 30),
                "created_at": datetime(2026, 12, 3, 10, 0),
            }
        ]
        with patch.object(
            task_agent.task_service, "get_user_tasks", return_value=tasks
        ) as get_tasks:
            result = task_agent.dispatch_tool_call(
                "get_user_tasks",
                {"status": "Pending", "priority": "High"},
            )

        get_tasks.assert_called_once_with(status="Pending", priority="High")
        self.assertEqual(result["result"][0]["due_date"], "2026-12-04")
        self.assertEqual(result["result"][0]["due_time"], "09:30:00")
        self.assertEqual(
            result["result"][0]["created_at"],
            "2026-12-03T10:00:00",
        )

    def test_task_update(self):
        with patch.object(
            task_agent.task_service, "update_task", return_value=True
        ) as update:
            result = task_agent.dispatch_tool_call(
                "update_task",
                {"task_id": 21, "priority": "High", "due_date": None},
            )

        self.assertEqual(result, {"ok": True, "result": True})
        update.assert_called_once_with(
            task_id=21,
            priority="High",
            due_date=None,
        )

    def test_task_completion(self):
        with patch.object(
            task_agent.task_service, "complete_task", return_value=True
        ) as complete:
            result = task_agent.dispatch_tool_call(
                "complete_task",
                {"task_id": 21},
            )

        self.assertEqual(result, {"ok": True, "result": True})
        complete.assert_called_once_with(task_id=21)

    def test_invalid_tool_name(self):
        result = task_agent.dispatch_tool_call(
            "run_sql",
            {"query": "DELETE FROM tasks"},
        )

        self.assertFalse(result["ok"])
        self.assertNotIn("query", result)

    def test_invalid_arguments_are_rejected_before_service_call(self):
        with patch.object(task_agent.task_service, "create_task") as create:
            result = task_agent.dispatch_tool_call(
                "create_task",
                {"title": "   ", "user_id": 99},
            )

        self.assertFalse(result["ok"])
        create.assert_not_called()

    def test_task_service_errors_are_sanitized(self):
        cases = (
            (
                task_agent.TaskDatabaseError,
                "Task storage is temporarily unavailable.",
            ),
            (
                task_agent.TaskNotFoundError,
                "That task could not be found or is unavailable.",
            ),
            (
                task_agent.TaskValidationError,
                "One or more task details are invalid.",
            ),
            (
                task_agent.AuthenticationRequiredError,
                "Your session is no longer valid. Please sign in again.",
            ),
        )
        for error_type, safe_message in cases:
            with self.subTest(error_type=error_type.__name__):
                with patch.object(
                    task_agent.task_service,
                    "create_task",
                    side_effect=error_type("secret detail"),
                ):
                    result = task_agent.dispatch_tool_call(
                        "create_task",
                        {"title": "Plan"},
                    )

                self.assertEqual(
                    result,
                    {"ok": False, "error": safe_message},
                )
                self.assertNotIn("secret", result["error"])

    def test_delete_request_asks_for_confirmation_without_deleting(self):
        with (
            patch.object(
                task_agent.task_service,
                "get_user_tasks",
                return_value=[{"id": 21, "title": "Pay rent"}],
            ),
            patch.object(task_agent.task_service, "delete_task") as delete,
        ):
            with self.assertRaises(
                task_agent.TaskDeletionConfirmationRequired
            ) as raised:
                task_agent.dispatch_tool_call(
                    "delete_task",
                    {"task_id": 21},
                )

        self.assertEqual(raised.exception.task_id, 21)
        self.assertEqual(raised.exception.title, "Pay rent")
        delete.assert_not_called()

        with patch.object(
            chat_routes,
            "generate_reply",
            side_effect=raised.exception,
        ):
            response = self._post_chat("Delete task 21")

        self.assertIn("Pay rent", response.json["response"])
        self.assertIn("confirm delete 21", response.json["response"])
        with self.client.session_transaction() as client_session:
            self.assertEqual(
                client_session[chat_routes.PENDING_DELETE_SESSION_KEY],
                {"task_id": 21, "title": "Pay rent"},
            )

    def test_confirmation_executes_pending_deletion(self):
        with self.client.session_transaction() as client_session:
            client_session[chat_routes.PENDING_DELETE_SESSION_KEY] = {
                "task_id": 21,
                "title": "Pay rent",
            }

        with patch.object(
            task_agent.task_service, "delete_task", return_value=True
        ) as delete:
            response = self._post_chat("confirm delete 21")

        delete.assert_called_once_with(21)
        self.assertIn("Deleted", response.json["response"])
        with self.client.session_transaction() as client_session:
            self.assertNotIn(
                chat_routes.PENDING_DELETE_SESSION_KEY,
                client_session,
            )

    def test_cancellation_clears_pending_deletion(self):
        with self.client.session_transaction() as client_session:
            client_session[chat_routes.PENDING_DELETE_SESSION_KEY] = {
                "task_id": 21,
                "title": "Pay rent",
            }

        with patch.object(task_agent.task_service, "delete_task") as delete:
            response = self._post_chat("cancel")

        delete.assert_not_called()
        self.assertIn("cancelled", response.json["response"])
        with self.client.session_transaction() as client_session:
            self.assertNotIn(
                chat_routes.PENDING_DELETE_SESSION_KEY,
                client_session,
            )

    def test_second_delete_request_cannot_overwrite_pending_deletion(self):
        with self.client.session_transaction() as client_session:
            client_session[chat_routes.PENDING_DELETE_SESSION_KEY] = {
                "task_id": 21,
                "title": "Pay rent",
            }

        with patch.object(chat_routes, "generate_reply") as generate:
            response = self._post_chat("Delete task 99")

        generate.assert_not_called()
        self.assertIn("confirm delete 21", response.json["response"])
        with self.client.session_transaction() as client_session:
            self.assertEqual(
                client_session[chat_routes.PENDING_DELETE_SESSION_KEY],
                {"task_id": 21, "title": "Pay rent"},
            )

    def test_affirmative_message_without_pending_deletion_is_not_confirmation(self):
        with patch.object(
            chat_routes,
            "generate_reply",
            return_value="What would you like me to confirm?",
        ) as generate:
            with patch.object(
                task_agent.task_service, "delete_task"
            ) as delete:
                response = self._post_chat("yes")

        generate.assert_called_once()
        delete.assert_not_called()
        self.assertEqual(
            response.json["response"],
            "What would you like me to confirm?",
        )

    def test_gemini_function_call_round_trip_is_manual_and_limited(self):
        function_call = types.FunctionCall(
            name="create_task",
            args={"title": "Plan the day"},
            id="call-1",
        )
        model_content = types.Content(
            role="model",
            parts=[
                types.Part.from_function_call(
                    name="create_task",
                    args={"title": "Plan the day"},
                )
            ],
        )
        first_response = SimpleNamespace(
            function_calls=[function_call],
            candidates=[SimpleNamespace(content=model_content)],
            text=None,
        )
        final_response = SimpleNamespace(
            function_calls=None,
            candidates=[],
            text="Your task was created.",
        )
        client = Mock()
        client.models.generate_content.side_effect = [
            first_response,
            final_response,
        ]

        with (
            patch.dict(
                "os.environ",
                {"GEMINI_API_KEY": "test-key", "GEMINI_MODEL": "test-model"},
            ),
            patch.object(gemini_service, "_get_client", return_value=client),
            patch.object(
                task_agent.task_service,
                "create_task",
                return_value=21,
            ),
        ):
            reply = gemini_service.generate_reply(
                [{"role": "user", "message": "Add a task to plan the day"}]
            )

        self.assertEqual(reply, "Your task was created.")
        self.assertEqual(client.models.generate_content.call_count, 2)
        first_call = client.models.generate_content.call_args_list[0]
        function_calling_config = (
            first_call.kwargs["config"]
            .tool_config.function_calling_config
        )
        self.assertEqual(function_calling_config.mode.value, "AUTO")
        self.assertIsNone(function_calling_config.allowed_function_names)
        serialized_config = first_call.kwargs["config"].model_dump(
            mode="json",
            exclude_none=True,
        )
        self.assertNotIn(
            "allowed_function_names",
            serialized_config["tool_config"]["function_calling_config"],
        )
        self.assertTrue(
            first_call.kwargs["config"].automatic_function_calling.disable
        )
        self.assertEqual(
            len(first_call.kwargs["config"].tools[0].function_declarations),
            5,
        )
        final_contents = client.models.generate_content.call_args_list[1].kwargs[
            "contents"
        ]
        self.assertEqual(final_contents[-2].role, "model")
        self.assertEqual(final_contents[-1].role, "user")
        self.assertEqual(
            final_contents[-1].parts[0].function_response.response,
            {"ok": True, "result": 21},
        )

    def test_gemini_function_call_loop_stops_at_round_limit(self):
        function_call = types.FunctionCall(
            name="get_user_tasks",
            args={},
            id="call-1",
        )
        function_response = SimpleNamespace(
            function_calls=[function_call],
            candidates=[
                SimpleNamespace(
                    content=types.Content(
                        role="model",
                        parts=[
                            types.Part.from_function_call(
                                name="get_user_tasks",
                                args={},
                            )
                        ],
                    )
                )
            ],
            text=None,
        )
        client = Mock()
        client.models.generate_content.return_value = function_response

        with (
            patch.dict(
                "os.environ",
                {"GEMINI_API_KEY": "test-key", "GEMINI_MODEL": "test-model"},
            ),
            patch.object(gemini_service, "_get_client", return_value=client),
            patch.object(
                gemini_service,
                "dispatch_tool_call",
                return_value={"ok": True, "result": []},
            ) as dispatch,
        ):
            with self.assertRaises(gemini_service.GeminiResponseError):
                gemini_service.generate_reply(
                    [{"role": "user", "message": "Show my tasks"}]
                )

        self.assertEqual(
            client.models.generate_content.call_count,
            gemini_service.MAX_TOOL_CALLING_ROUNDS + 1,
        )
        self.assertEqual(dispatch.call_count, gemini_service.MAX_TOOL_CALLING_ROUNDS)


if __name__ == "__main__":
    unittest.main()
