import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from flask import Flask

import routes.reminders as reminders_routes
from services.reminder_service import (
    AuthenticationRequiredError,
    ReminderDatabaseError,
    ReminderNotFoundError,
    ReminderValidationError,
)


class ReminderRoutesTests(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__)
        self.app.config.update(SECRET_KEY="test-secret", TESTING=True)
        self.app.register_blueprint(reminders_routes.reminders_bp)
        self.client = self.app.test_client()
        with self.client.session_transaction() as client_session:
            client_session["user_id"] = 17

    def test_get_reminders_returns_all_and_serializes_datetime(self):
        reminder = {
            "id": 3,
            "title": "Plan",
            "description": None,
            "reminder_at": datetime(2026, 12, 5, 9, 30, tzinfo=timezone.utc),
            "created_at": datetime(2026, 12, 4, 9, 30),
            "status": "Pending",
        }
        with patch.object(
            reminders_routes,
            "get_user_reminders",
            return_value=[reminder],
        ) as get:
            response = self.client.get("/api/reminders")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json["reminders"][0]["reminder_at"],
            "2026-12-05T09:30:00+00:00",
        )
        self.assertEqual(
            response.json["reminders"][0]["created_at"],
            "2026-12-04T09:30:00",
        )
        get.assert_called_once_with()

    def test_get_reminders_uses_search_for_non_empty_query(self):
        with patch.object(
            reminders_routes,
            "search_reminders",
            return_value=[],
        ) as search:
            response = self.client.get("/api/reminders?search=meeting")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json, {"reminders": []})
        search.assert_called_once_with("meeting")

    def test_get_reminders_uses_list_for_empty_search(self):
        with patch.object(
            reminders_routes,
            "get_user_reminders",
            return_value=[],
        ) as get:
            response = self.client.get("/api/reminders?search=%20%20")

        self.assertEqual(response.status_code, 200)
        get.assert_called_once_with()

    def test_post_creates_reminder_and_returns_details(self):
        reminder_at = datetime(2026, 12, 5, 9, 30)
        reminder = {
            "id": 4,
            "title": "Plan",
            "description": "Review",
            "reminder_at": reminder_at,
            "status": "Pending",
        }
        with (
            patch.object(
                reminders_routes,
                "create_reminder",
                return_value=4,
            ) as create,
            patch.object(
                reminders_routes,
                "get_reminder_by_id",
                return_value=reminder,
            ) as get,
        ):
            response = self.client.post(
                "/api/reminders",
                json={
                    "title": "Plan",
                    "description": "Review",
                    "reminder_at": "2026-12-05T09:30:00",
                },
            )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json["reminder"]["id"], 4)
        self.assertEqual(
            response.json["reminder"]["reminder_at"],
            "2026-12-05T09:30:00",
        )
        create.assert_called_once_with("Plan", "Review", reminder_at)
        get.assert_called_once_with(4)

    def test_post_defaults_optional_description_to_none(self):
        with (
            patch.object(
                reminders_routes,
                "create_reminder",
                return_value=5,
            ) as create,
            patch.object(
                reminders_routes,
                "get_reminder_by_id",
                return_value={
                    "id": 5,
                    "title": "Plan",
                    "description": None,
                    "reminder_at": datetime(2026, 12, 5, 9),
                },
            ),
        ):
            response = self.client.post(
                "/api/reminders",
                json={
                    "title": "Plan",
                    "reminder_at": "2026-12-05T09:00:00",
                },
            )

        self.assertEqual(response.status_code, 201)
        create.assert_called_once_with(
            "Plan",
            None,
            datetime(2026, 12, 5, 9),
        )

    def test_post_rejects_non_json_invalid_shape_and_invalid_fields(self):
        non_json = self.client.post(
            "/api/reminders",
            data="title=Plan",
        )
        invalid_shape = self.client.post(
            "/api/reminders",
            json=["Plan"],
        )
        missing_fields = self.client.post(
            "/api/reminders",
            json={"title": "Plan"},
        )
        invalid_datetime = self.client.post(
            "/api/reminders",
            json={
                "title": "Plan",
                "reminder_at": "not-a-datetime",
            },
        )
        date_only = self.client.post(
            "/api/reminders",
            json={
                "title": "Plan",
                "reminder_at": "2026-12-05",
            },
        )
        timezone_aware = self.client.post(
            "/api/reminders",
            json={
                "title": "Plan",
                "reminder_at": "2026-12-05T09:00:00+02:00",
            },
        )
        unexpected_user_id = self.client.post(
            "/api/reminders",
            json={
                "title": "Plan",
                "reminder_at": "2026-12-05T09:00:00",
                "user_id": 18,
            },
        )

        self.assertEqual(non_json.status_code, 415)
        self.assertEqual(invalid_shape.status_code, 400)
        self.assertEqual(missing_fields.status_code, 400)
        self.assertEqual(invalid_datetime.status_code, 400)
        self.assertEqual(date_only.status_code, 400)
        self.assertEqual(timezone_aware.status_code, 400)
        self.assertEqual(unexpected_user_id.status_code, 400)

    def test_get_reminder_returns_one_reminder(self):
        reminder = {
            "id": 7,
            "title": "Plan",
            "reminder_at": datetime(2026, 12, 5, 9),
            "status": "Pending",
        }
        with patch.object(
            reminders_routes,
            "get_reminder_by_id",
            return_value=reminder,
        ) as get:
            response = self.client.get("/api/reminders/7")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json["reminder"]["reminder_at"],
            "2026-12-05T09:00:00",
        )
        get.assert_called_once_with(7)

    def test_get_reminder_maps_missing_reminder(self):
        with patch.object(
            reminders_routes,
            "get_reminder_by_id",
            side_effect=ReminderNotFoundError("internal detail"),
        ):
            response = self.client.get("/api/reminders/99")

        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json, {"error": "Reminder not found."})

    def test_patch_updates_only_supplied_fields(self):
        updated = {
            "id": 8,
            "title": "Updated",
            "reminder_at": datetime(2026, 12, 6, 10),
            "status": "Pending",
        }
        with (
            patch.object(
                reminders_routes,
                "update_reminder",
                return_value=True,
            ) as update,
            patch.object(
                reminders_routes,
                "get_reminder_by_id",
                return_value=updated,
            ),
        ):
            response = self.client.patch(
                "/api/reminders/8",
                json={
                    "title": "Updated",
                    "reminder_at": "2026-12-06T10:00:00",
                },
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["reminder"]["title"], "Updated")
        update.assert_called_once_with(
            8,
            title="Updated",
            reminder_at=datetime(2026, 12, 6, 10),
        )

    def test_patch_rejects_empty_invalid_and_non_json_payloads(self):
        empty = self.client.patch("/api/reminders/8", json={})
        invalid_field = self.client.patch(
            "/api/reminders/8",
            json={"user_id": 17},
        )
        invalid_title_type = self.client.patch(
            "/api/reminders/8",
            json={"title": None},
        )
        invalid_status_type = self.client.patch(
            "/api/reminders/8",
            json={"status": 1},
        )
        invalid_status = self.client.patch(
            "/api/reminders/8",
            json={"status": "Unknown"},
        )
        invalid_datetime = self.client.patch(
            "/api/reminders/8",
            json={"reminder_at": "not-a-datetime"},
        )
        non_json = self.client.patch(
            "/api/reminders/8",
            data="title=Updated",
        )

        self.assertEqual(empty.status_code, 400)
        self.assertEqual(invalid_field.status_code, 400)
        self.assertEqual(invalid_title_type.status_code, 400)
        self.assertEqual(invalid_status_type.status_code, 400)
        self.assertEqual(invalid_status.status_code, 400)
        self.assertEqual(invalid_datetime.status_code, 400)
        self.assertEqual(non_json.status_code, 415)

    def test_complete_endpoint_marks_reminder_complete(self):
        completed = {
            "id": 10,
            "title": "Plan",
            "reminder_at": datetime(2026, 12, 5, 9),
            "status": "Completed",
        }
        with (
            patch.object(
                reminders_routes,
                "complete_reminder",
                return_value=True,
            ) as complete,
            patch.object(
                reminders_routes,
                "get_reminder_by_id",
                return_value=completed,
            ) as get,
        ):
            response = self.client.patch("/api/reminders/10/complete")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["reminder"]["status"], "Completed")
        complete.assert_called_once_with(10)
        get.assert_called_once_with(10)

    def test_delete_requires_json_confirmation(self):
        with patch.object(reminders_routes, "delete_reminder") as delete:
            non_json = self.client.delete(
                "/api/reminders/10",
                data="confirm=true",
            )
            missing = self.client.delete("/api/reminders/10", json={})
            rejected = self.client.delete(
                "/api/reminders/10",
                json={"confirm": False},
            )

        self.assertEqual(non_json.status_code, 415)
        self.assertEqual(missing.status_code, 400)
        self.assertEqual(rejected.status_code, 400)
        delete.assert_not_called()

    def test_delete_with_confirmation_deletes_reminder(self):
        with patch.object(
            reminders_routes,
            "delete_reminder",
            return_value=True,
        ) as delete:
            response = self.client.delete(
                "/api/reminders/10",
                json={"confirm": True},
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json,
            {
                "deleted": True,
                "message": "Reminder deleted successfully.",
            },
        )
        delete.assert_called_once_with(10)

    def test_service_errors_are_mapped_to_safe_statuses(self):
        cases = (
            (
                AuthenticationRequiredError("internal detail"),
                401,
                "Authentication is required.",
            ),
            (
                ReminderValidationError("Invalid title."),
                400,
                "Invalid title.",
            ),
            (
                ReminderNotFoundError("internal detail"),
                404,
                "Reminder not found.",
            ),
            (
                ReminderDatabaseError("secret database detail"),
                503,
                "Reminders are temporarily unavailable.",
            ),
        )
        for error, status, message in cases:
            with self.subTest(error=type(error).__name__):
                with patch.object(
                    reminders_routes,
                    "get_reminder_by_id",
                    side_effect=error,
                ):
                    response = self.client.get("/api/reminders/8")

                self.assertEqual(response.status_code, status)
                self.assertEqual(response.json, {"error": message})
                self.assertNotIn("secret", response.get_data(as_text=True))
                self.assertNotIn("internal detail", response.get_data(as_text=True))

    def test_every_endpoint_requires_authentication(self):
        unauthenticated = self.app.test_client()
        responses = (
            unauthenticated.get("/api/reminders"),
            unauthenticated.post(
                "/api/reminders",
                json={
                    "title": "Plan",
                    "reminder_at": "2026-12-05T09:00:00",
                },
            ),
            unauthenticated.get("/api/reminders/1"),
            unauthenticated.patch(
                "/api/reminders/1",
                json={"title": "Updated"},
            ),
            unauthenticated.patch("/api/reminders/1/complete"),
            unauthenticated.delete(
                "/api/reminders/1",
                json={"confirm": True},
            ),
        )
        self.assertEqual(
            [response.status_code for response in responses],
            [401] * 6,
        )


if __name__ == "__main__":
    unittest.main()
