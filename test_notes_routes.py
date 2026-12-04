import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from flask import Flask

import routes.notes as notes_routes
from services.note_service import (
    AuthenticationRequiredError,
    NoteDatabaseError,
    NoteNotFoundError,
    NoteValidationError,
)


class NotesRoutesTests(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__)
        self.app.config.update(SECRET_KEY="test-secret", TESTING=True)
        self.app.register_blueprint(notes_routes.notes_bp)
        self.client = self.app.test_client()
        with self.client.session_transaction() as client_session:
            client_session["user_id"] = 17

    def test_get_notes_returns_all_notes_and_serializes_datetimes(self):
        note = {
            "id": 3,
            "title": "Plan",
            "content": "",
            "created_at": datetime(2026, 12, 3, 10, 30, tzinfo=timezone.utc),
        }
        with patch.object(notes_routes, "get_user_notes", return_value=[note]) as get:
            response = self.client.get("/api/notes")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["notes"][0]["created_at"], "2026-12-03T10:30:00+00:00")
        get.assert_called_once_with()

    def test_get_notes_uses_search_for_non_empty_query(self):
        with patch.object(notes_routes, "search_notes", return_value=[]) as search:
            response = self.client.get("/api/notes?search=meeting")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json, {"notes": []})
        search.assert_called_once_with("meeting")

    def test_get_notes_uses_list_for_empty_search(self):
        with patch.object(notes_routes, "get_user_notes", return_value=[]) as get:
            response = self.client.get("/api/notes?search=%20%20")

        self.assertEqual(response.status_code, 200)
        get.assert_called_once_with()

    def test_post_creates_note_and_returns_details(self):
        note = {
            "id": 4,
            "title": "Plan",
            "content": "Today",
            "created_at": datetime(2026, 12, 3, 12, 0),
        }
        with (
            patch.object(notes_routes, "create_note", return_value=4) as create,
            patch.object(notes_routes, "get_note_by_id", return_value=note) as get,
        ):
            response = self.client.post(
                "/api/notes",
                json={"title": "Plan", "content": "Today"},
            )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json["note"]["id"], 4)
        self.assertEqual(response.json["note"]["created_at"], "2026-12-03T12:00:00")
        create.assert_called_once_with("Plan", "Today")
        get.assert_called_once_with(4)

    def test_post_defaults_optional_content_to_empty_string(self):
        with (
            patch.object(notes_routes, "create_note", return_value=4) as create,
            patch.object(
                notes_routes,
                "get_note_by_id",
                return_value={"id": 4, "title": "Plan", "content": ""},
            ),
        ):
            response = self.client.post("/api/notes", json={"title": "Plan"})

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json["note"]["content"], "")
        create.assert_called_once_with("Plan", "")

    def test_post_rejects_non_json_and_invalid_json_shape(self):
        non_json = self.client.post("/api/notes", data="title=Plan")
        invalid_shape = self.client.post("/api/notes", json=["Plan"])

        self.assertEqual(non_json.status_code, 415)
        self.assertEqual(invalid_shape.status_code, 400)

    def test_post_maps_note_validation_error(self):
        with patch.object(
            notes_routes,
            "create_note",
            side_effect=NoteValidationError("Note title is required."),
        ):
            response = self.client.post("/api/notes", json={"content": "Body"})

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json, {"error": "Note title is required."})

    def test_get_note_returns_one_note(self):
        note = {"id": 5, "title": "Plan", "content": ""}
        with patch.object(notes_routes, "get_note_by_id", return_value=note) as get:
            response = self.client.get("/api/notes/5")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json, {"note": note})
        get.assert_called_once_with(5)

    def test_get_note_maps_not_found(self):
        with patch.object(
            notes_routes,
            "get_note_by_id",
            side_effect=NoteNotFoundError("internal detail"),
        ):
            response = self.client.get("/api/notes/99")

        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json, {"error": "Note not found."})

    def test_patch_updates_only_supplied_fields(self):
        updated = {"id": 6, "title": "Plan", "content": ""}
        with (
            patch.object(notes_routes, "update_note", return_value=True) as update,
            patch.object(notes_routes, "get_note_by_id", return_value=updated),
        ):
            response = self.client.patch("/api/notes/6", json={"content": ""})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json, {"note": updated})
        update.assert_called_once_with(6, content="")

    def test_patch_rejects_empty_or_invalid_payload(self):
        empty = self.client.patch("/api/notes/6", json={})
        invalid_field = self.client.patch("/api/notes/6", json={"user_id": 17})
        invalid_type = self.client.patch("/api/notes/6", json={"content": None})

        self.assertEqual(empty.status_code, 400)
        self.assertEqual(invalid_field.status_code, 400)
        self.assertEqual(invalid_type.status_code, 400)

    def test_delete_requires_confirmation(self):
        with patch.object(notes_routes, "delete_note") as delete:
            missing = self.client.delete("/api/notes/7", json={})
            rejected = self.client.delete("/api/notes/7", json={"confirm": False})

        self.assertEqual(missing.status_code, 400)
        self.assertEqual(rejected.status_code, 400)
        delete.assert_not_called()

    def test_delete_with_confirmation_deletes_note(self):
        with patch.object(notes_routes, "delete_note", return_value=True) as delete:
            response = self.client.delete(
                "/api/notes/7",
                json={"confirm": True},
            )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json["deleted"])
        delete.assert_called_once_with(7)

    def test_delete_rejects_non_json(self):
        response = self.client.delete("/api/notes/7", data="confirm=true")

        self.assertEqual(response.status_code, 415)

    def test_service_errors_are_mapped_to_safe_statuses(self):
        cases = (
            (AuthenticationRequiredError("internal detail"), 401, "Authentication is required."),
            (NoteValidationError("Invalid title."), 400, "Invalid title."),
            (NoteNotFoundError("internal detail"), 404, "Note not found."),
            (NoteDatabaseError("secret database detail"), 503, "Notes are temporarily unavailable."),
        )
        for error, status, message in cases:
            with self.subTest(error=type(error).__name__):
                with patch.object(
                    notes_routes,
                    "get_note_by_id",
                    side_effect=error,
                ):
                    response = self.client.get("/api/notes/8")

                self.assertEqual(response.status_code, status)
                self.assertEqual(response.json, {"error": message})

    def test_every_endpoint_requires_authentication(self):
        unauthenticated = self.app.test_client()
        responses = (
            unauthenticated.get("/api/notes"),
            unauthenticated.post("/api/notes", json={"title": "Plan"}),
            unauthenticated.get("/api/notes/1"),
            unauthenticated.patch("/api/notes/1", json={"title": "Updated"}),
            unauthenticated.delete("/api/notes/1", json={"confirm": True}),
        )

        self.assertEqual([response.status_code for response in responses], [401] * 5)


if __name__ == "__main__":
    unittest.main()
