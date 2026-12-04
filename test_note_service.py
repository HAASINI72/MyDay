import os
import sys
import uuid

from dotenv import load_dotenv
from flask import Flask, session

from config.database import get_db_connection
from services import note_service
from services.note_service import (
    AuthenticationRequiredError,
    NoteNotFoundError,
)

load_dotenv()


def _existing_user_id():
    if os.getenv("DB_NAME") != "myday_ai":
        raise RuntimeError("DB_NAME must be set to myday_ai before running this test.")

    connection = get_db_connection()
    if connection is None:
        raise RuntimeError("Could not connect to the configured MySQL database.")

    cursor = None
    try:
        cursor = connection.cursor()
        cursor.execute("SELECT id FROM users ORDER BY id LIMIT 1")
        row = cursor.fetchone()
        if row is None:
            raise RuntimeError("The users table contains no existing users.")
        return row[0]
    finally:
        try:
            if cursor is not None:
                cursor.close()
        finally:
            connection.close()


def _verify_cleanup(note_id, user_id):
    connection = get_db_connection()
    if connection is None:
        raise RuntimeError("Could not connect to verify test-note cleanup.")

    cursor = None
    try:
        cursor = connection.cursor()
        cursor.execute(
            "SELECT id FROM notes WHERE id = %s AND user_id = %s LIMIT 1",
            (note_id, user_id),
        )
        return cursor.fetchone() is None
    finally:
        try:
            if cursor is not None:
                cursor.close()
        finally:
            connection.close()


def _report(results, operation, passed, detail):
    status = "PASS" if passed else "FAIL"
    print(f"{status}: {operation} — {detail}")
    results.append(passed)


def _test_unauthenticated_access(app):
    with app.test_request_context("/"):
        session.clear()
        try:
            note_service.get_user_notes()
        except AuthenticationRequiredError:
            return True, "service rejected a request without a session user"
        except Exception as error:
            return False, f"unexpected {type(error).__name__}"
        return False, "service allowed a request without a session user"


def main():
    results = []
    user_id = None
    note_id = None
    created = False
    title_suffix = uuid.uuid4().hex
    original_title = f"MyDay AI Test Note {title_suffix}"
    updated_title = f"Updated MyDay AI Test Note {title_suffix}"
    app = Flask(__name__)
    app.config["SECRET_KEY"] = os.getenv(
        "FLASK_SECRET_KEY",
        "note-service-integration-test",
    )

    try:
        user_id = _existing_user_id()
        print(f"Using existing user ID {user_id} in the configured database.")
    except Exception as error:
        _report(
            results,
            "existing user lookup",
            False,
            f"{type(error).__name__}: {error}",
        )

    if user_id is not None:
        with app.test_request_context("/"):
            session["user_id"] = user_id
            try:
                try:
                    note_id = note_service.create_note(
                        original_title,
                        "Testing note creation",
                    )
                    created = isinstance(note_id, int) and note_id > 0
                    _report(
                        results,
                        "create_note",
                        created,
                        f"created unique test note (ID {note_id})"
                        if created
                        else "service returned an invalid note ID",
                    )
                except Exception as error:
                    _report(
                        results,
                        "create_note",
                        False,
                        f"{type(error).__name__}: {error}",
                    )

                if created:
                    try:
                        user_notes = note_service.get_user_notes()
                        listed = any(
                            note.get("id") == note_id
                            and note.get("title") == original_title
                            for note in user_notes
                        )
                        _report(
                            results,
                            "get_user_notes",
                            listed,
                            "created note was present in the user's list"
                            if listed
                            else "created note was not present in the user's list",
                        )
                    except Exception as error:
                        _report(
                            results,
                            "get_user_notes",
                            False,
                            f"{type(error).__name__}: {error}",
                        )

                    try:
                        matches = note_service.search_notes(original_title)
                        found = any(
                            note.get("id") == note_id for note in matches
                        )
                        _report(
                            results,
                            "search_notes",
                            found,
                            "unique test title was found"
                            if found
                            else "unique test title was not found",
                        )
                    except Exception as error:
                        _report(
                            results,
                            "search_notes",
                            False,
                            f"{type(error).__name__}: {error}",
                        )

                    try:
                        note = note_service.get_note_by_id(note_id)
                        found = (
                            note.get("id") == note_id
                            and note.get("title") == original_title
                            and note.get("content") == "Testing note creation"
                        )
                        _report(
                            results,
                            "get_note_by_id",
                            found,
                            "retrieved the created note"
                            if found
                            else "retrieved note fields did not match",
                        )
                    except Exception as error:
                        _report(
                            results,
                            "get_note_by_id",
                            False,
                            f"{type(error).__name__}: {error}",
                        )

                    try:
                        updated = note_service.update_note(
                            note_id,
                            title=updated_title,
                            content="Testing note update",
                        )
                        note = note_service.get_note_by_id(note_id)
                        updated = (
                            updated is True
                            and note.get("title") == updated_title
                            and note.get("content") == "Testing note update"
                        )
                        _report(
                            results,
                            "update_note",
                            updated,
                            "title and content were updated"
                            if updated
                            else "updated note fields did not match",
                        )
                    except Exception as error:
                        _report(
                            results,
                            "update_note",
                            False,
                            f"{type(error).__name__}: {error}",
                        )

                    try:
                        deleted = note_service.delete_note(note_id)
                        _report(
                            results,
                            "delete_note",
                            deleted is True,
                            "deleted the test note"
                            if deleted is True
                            else "service did not confirm deletion",
                        )
                    except Exception as error:
                        _report(
                            results,
                            "delete_note",
                            False,
                            f"{type(error).__name__}: {error}",
                        )
                else:
                    for operation in (
                        "get_user_notes",
                        "search_notes",
                        "get_note_by_id",
                        "update_note",
                        "delete_note",
                    ):
                        _report(
                            results,
                            operation,
                            False,
                            "not run because test-note creation failed",
                        )
            finally:
                if note_id is not None:
                    try:
                        note_service.delete_note(note_id)
                    except NoteNotFoundError:
                        pass
                    except Exception as error:
                        _report(
                            results,
                            "cleanup",
                            False,
                            f"service deletion failed: {type(error).__name__}: {error}",
                        )

                    try:
                        cleaned = _verify_cleanup(note_id, user_id)
                        _report(
                            results,
                            "cleanup verification",
                            cleaned,
                            "test note is absent"
                            if cleaned
                            else "test note still exists",
                        )
                    except Exception as error:
                        _report(
                            results,
                            "cleanup verification",
                            False,
                            f"{type(error).__name__}: {error}",
                        )
                else:
                    _report(
                        results,
                        "cleanup verification",
                        True,
                        "no test note was created",
                    )
    else:
        for operation in (
            "create_note",
            "get_user_notes",
            "search_notes",
            "get_note_by_id",
            "update_note",
            "delete_note",
        ):
            _report(
                results,
                operation,
                False,
                "not run because no existing user ID was available",
            )

    passed, detail = _test_unauthenticated_access(app)
    _report(results, "unauthenticated access", passed, detail)

    if all(results):
        print("All Note Service integration checks passed.")
        return 0
    print("One or more Note Service integration checks failed.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
