import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from flask import Flask

import routes.events as events_routes
from services.event_service import (
    AuthenticationRequiredError,
    EventDatabaseError,
    EventNotFoundError,
    EventValidationError,
)


class EventsRoutesTests(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__)
        self.app.config.update(SECRET_KEY="test-secret", TESTING=True)
        self.app.register_blueprint(events_routes.events_bp)
        self.client = self.app.test_client()
        with self.client.session_transaction() as client_session:
            client_session["user_id"] = 17

    def test_get_events_returns_all_and_serializes_datetimes(self):
        event = {
            "id": 3,
            "title": "Class",
            "description": None,
            "start_time": datetime(2026, 12, 5, 9, 30, tzinfo=timezone.utc),
            "end_time": datetime(2026, 12, 5, 10, 30),
            "created_at": datetime(2026, 12, 4, 9),
        }
        with patch.object(
            events_routes,
            "get_user_events",
            return_value=[event],
        ) as get:
            response = self.client.get("/api/events")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json["events"][0]["start_time"],
            "2026-12-05T09:30:00+00:00",
        )
        self.assertEqual(
            response.json["events"][0]["end_time"],
            "2026-12-05T10:30:00",
        )
        get.assert_called_once_with()

    def test_get_events_searches_for_non_empty_query(self):
        with patch.object(
            events_routes,
            "search_events",
            return_value=[],
        ) as search:
            response = self.client.get("/api/events?search=class")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json, {"events": []})
        search.assert_called_once_with("class")

    def test_get_events_uses_list_for_empty_search(self):
        with patch.object(
            events_routes,
            "get_user_events",
            return_value=[],
        ) as get:
            response = self.client.get("/api/events?search=%20%20")

        self.assertEqual(response.status_code, 200)
        get.assert_called_once_with()

    def test_post_creates_event_and_returns_details(self):
        start = datetime(2026, 12, 5, 9, 30)
        end = datetime(2026, 12, 5, 10, 30)
        event = {
            "id": 4,
            "title": "Class",
            "description": "Review",
            "start_time": start,
            "end_time": end,
        }
        with (
            patch.object(
                events_routes,
                "create_event",
                return_value=4,
            ) as create,
            patch.object(
                events_routes,
                "get_event_by_id",
                return_value=event,
            ) as get,
        ):
            response = self.client.post(
                "/api/events",
                json={
                    "title": "Class",
                    "description": "Review",
                    "start_time": "2026-12-05T09:30:00",
                    "end_time": "2026-12-05T10:30:00",
                },
            )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json["event"]["id"], 4)
        create.assert_called_once_with("Class", "Review", start, end)
        get.assert_called_once_with(4)

    def test_post_supports_nullable_end_time_and_default_description(self):
        start = datetime(2026, 12, 5, 9, 30)
        with (
            patch.object(
                events_routes,
                "create_event",
                return_value=5,
            ) as create,
            patch.object(
                events_routes,
                "get_event_by_id",
                return_value={
                    "id": 5,
                    "title": "Class",
                    "description": None,
                    "start_time": start,
                    "end_time": None,
                },
            ),
        ):
            response = self.client.post(
                "/api/events",
                json={
                    "title": "Class",
                    "start_time": "2026-12-05T09:30:00",
                    "end_time": None,
                },
            )

        self.assertEqual(response.status_code, 201)
        create.assert_called_once_with("Class", None, start, None)
        self.assertIsNone(response.json["event"]["end_time"])

    def test_post_rejects_invalid_json_and_fields(self):
        non_json = self.client.post("/api/events", data="title=Class")
        invalid_shape = self.client.post("/api/events", json=["Class"])
        missing = self.client.post(
            "/api/events",
            json={"title": "Class"},
        )
        invalid_start = self.client.post(
            "/api/events",
            json={
                "title": "Class",
                "start_time": "not-a-datetime",
            },
        )
        invalid_end = self.client.post(
            "/api/events",
            json={
                "title": "Class",
                "start_time": "2026-12-05T09:30:00",
                "end_time": "2026-12-05",
            },
        )
        invalid_range = self.client.post(
            "/api/events",
            json={
                "title": "Class",
                "start_time": "2026-12-05T11:00:00",
                "end_time": "2026-12-05T10:00:00",
            },
        )
        timezone_aware = self.client.post(
            "/api/events",
            json={
                "title": "Class",
                "start_time": "2026-12-05T09:30:00+02:00",
            },
        )
        unexpected_user_id = self.client.post(
            "/api/events",
            json={
                "title": "Class",
                "start_time": "2026-12-05T09:30:00",
                "user_id": 18,
            },
        )

        self.assertEqual(non_json.status_code, 415)
        self.assertEqual(invalid_shape.status_code, 400)
        self.assertEqual(missing.status_code, 400)
        self.assertEqual(invalid_start.status_code, 400)
        self.assertEqual(invalid_end.status_code, 400)
        self.assertEqual(invalid_range.status_code, 400)
        self.assertEqual(timezone_aware.status_code, 400)
        self.assertEqual(unexpected_user_id.status_code, 400)

    def test_get_event_returns_one_event(self):
        event = {
            "id": 7,
            "title": "Class",
            "start_time": datetime(2026, 12, 5, 9),
            "end_time": None,
        }
        with patch.object(
            events_routes,
            "get_event_by_id",
            return_value=event,
        ) as get:
            response = self.client.get("/api/events/7")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json["event"]["start_time"],
            "2026-12-05T09:00:00",
        )
        get.assert_called_once_with(7)

    def test_get_event_maps_not_found(self):
        with patch.object(
            events_routes,
            "get_event_by_id",
            side_effect=EventNotFoundError("internal detail"),
        ):
            response = self.client.get("/api/events/99")

        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json, {"error": "Event not found."})

    def test_patch_updates_partial_fields(self):
        updated = {
            "id": 8,
            "title": "Updated",
            "description": None,
            "start_time": datetime(2026, 12, 6, 10),
            "end_time": None,
        }
        with (
            patch.object(
                events_routes,
                "update_event",
                return_value=True,
            ) as update,
            patch.object(
                events_routes,
                "get_event_by_id",
                return_value=updated,
            ),
        ):
            response = self.client.patch(
                "/api/events/8",
                json={
                    "title": "Updated",
                    "end_time": None,
                },
            )

        self.assertEqual(response.status_code, 200)
        update.assert_called_once_with(
            8,
            title="Updated",
            end_time=None,
        )

    def test_patch_rejects_empty_invalid_and_non_json_payloads(self):
        empty = self.client.patch("/api/events/8", json={})
        invalid_field = self.client.patch(
            "/api/events/8",
            json={"user_id": 17},
        )
        invalid_title = self.client.patch(
            "/api/events/8",
            json={"title": None},
        )
        invalid_start = self.client.patch(
            "/api/events/8",
            json={"start_time": "not-a-datetime"},
        )
        invalid_end = self.client.patch(
            "/api/events/8",
            json={"end_time": "2026-12-05"},
        )
        non_json = self.client.patch(
            "/api/events/8",
            data="title=Updated",
        )

        self.assertEqual(empty.status_code, 400)
        self.assertEqual(invalid_field.status_code, 400)
        self.assertEqual(invalid_title.status_code, 400)
        self.assertEqual(invalid_start.status_code, 400)
        self.assertEqual(invalid_end.status_code, 400)
        self.assertEqual(non_json.status_code, 415)

    def test_delete_requires_confirmation(self):
        with patch.object(events_routes, "delete_event") as delete:
            non_json = self.client.delete(
                "/api/events/10",
                data="confirm=true",
            )
            missing = self.client.delete("/api/events/10", json={})
            rejected = self.client.delete(
                "/api/events/10",
                json={"confirm": False},
            )

        self.assertEqual(non_json.status_code, 415)
        self.assertEqual(missing.status_code, 400)
        self.assertEqual(rejected.status_code, 400)
        delete.assert_not_called()

    def test_delete_with_confirmation_deletes_event(self):
        with patch.object(
            events_routes,
            "delete_event",
            return_value=True,
        ) as delete:
            response = self.client.delete(
                "/api/events/10",
                json={"confirm": True},
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json,
            {
                "deleted": True,
                "message": "Event deleted successfully.",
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
                EventValidationError("Invalid title."),
                400,
                "Invalid title.",
            ),
            (
                EventNotFoundError("internal detail"),
                404,
                "Event not found.",
            ),
            (
                EventDatabaseError("secret database detail"),
                503,
                "Events are temporarily unavailable.",
            ),
        )
        for error, status, message in cases:
            with self.subTest(error=type(error).__name__):
                with patch.object(
                    events_routes,
                    "get_event_by_id",
                    side_effect=error,
                ):
                    response = self.client.get("/api/events/8")

                self.assertEqual(response.status_code, status)
                self.assertEqual(response.json, {"error": message})
                self.assertNotIn("secret", response.get_data(as_text=True))
                self.assertNotIn("internal detail", response.get_data(as_text=True))

    def test_every_endpoint_requires_authentication(self):
        unauthenticated = self.app.test_client()
        responses = (
            unauthenticated.get("/api/events"),
            unauthenticated.post(
                "/api/events",
                json={
                    "title": "Class",
                    "start_time": "2026-12-05T09:30:00",
                },
            ),
            unauthenticated.get("/api/events/1"),
            unauthenticated.patch(
                "/api/events/1",
                json={"title": "Updated"},
            ),
            unauthenticated.delete(
                "/api/events/1",
                json={"confirm": True},
            ),
        )
        self.assertEqual(
            [response.status_code for response in responses],
            [401] * 5,
        )


if __name__ == "__main__":
    unittest.main()
