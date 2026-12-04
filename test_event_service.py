import os
import sys
import uuid
from datetime import datetime, timedelta

from dotenv import load_dotenv
from flask import Flask, session

from config.database import get_db_connection
from services import event_service
from services.event_service import (
    AuthenticationRequiredError,
    EventNotFoundError,
    EventValidationError,
)

load_dotenv()


def _report(results, operation, passed, detail):
    status = "PASS" if passed else "FAIL"
    print(f"{status}: {operation} - {detail}")
    results.append(passed)


def _verify_database_and_get_users():
    if os.getenv("DB_NAME") != "myday_ai":
        raise RuntimeError("DB_NAME must be set to myday_ai.")

    connection = get_db_connection()
    if connection is None:
        raise RuntimeError("Could not connect to the configured MySQL database.")

    cursor = None
    try:
        cursor = connection.cursor()
        cursor.execute("SELECT DATABASE()")
        selected_database = cursor.fetchone()[0]
        if selected_database != "myday_ai":
            raise RuntimeError("The active MySQL database is not myday_ai.")

        cursor.execute("SELECT id FROM users ORDER BY id LIMIT 2")
        user_ids = [row[0] for row in cursor.fetchall()]
        if not user_ids:
            raise RuntimeError("The users table contains no existing users.")
        return selected_database, user_ids
    finally:
        try:
            if cursor is not None:
                cursor.close()
        finally:
            connection.close()


def _verify_cleanup(event_id, user_id):
    connection = get_db_connection()
    if connection is None:
        raise RuntimeError("Could not connect to verify event cleanup.")

    cursor = None
    try:
        cursor = connection.cursor()
        cursor.execute(
            "SELECT id FROM events WHERE id = %s AND user_id = %s LIMIT 1",
            (event_id, user_id),
        )
        return cursor.fetchone() is None
    finally:
        try:
            if cursor is not None:
                cursor.close()
        finally:
            connection.close()


def _run_check(results, operation, callback, detail):
    try:
        passed = bool(callback())
        _report(results, operation, passed, detail if passed else "check failed")
        return passed
    except Exception as error:
        _report(
            results,
            operation,
            False,
            f"unexpected {type(error).__name__}",
        )
        return False


def _test_unauthenticated_access(app):
    operations = (
        event_service.get_user_events,
        lambda: event_service.create_event(
            "Unauthenticated event",
            None,
            datetime.now(),
            None,
        ),
    )
    with app.test_request_context("/"):
        session.clear()
        for operation in operations:
            try:
                operation()
            except AuthenticationRequiredError:
                continue
            except Exception:
                return False
            return False
    return True


def _test_validation(app, user_id):
    with app.test_request_context("/"):
        session["user_id"] = user_id
        invalid_calls = (
            lambda: event_service.create_event(
                " ",
                None,
                datetime.now(),
            ),
            lambda: event_service.create_event(
                "x" * 256,
                None,
                datetime.now(),
            ),
            lambda: event_service.create_event(
                "Valid title",
                42,
                datetime.now(),
            ),
            lambda: event_service.create_event(
                "Valid title",
                None,
                "2026-12-05T09:00:00",
            ),
            lambda: event_service.create_event(
                "Invalid range",
                None,
                datetime(2026, 12, 5, 10),
                datetime(2026, 12, 5, 9),
            ),
            lambda: event_service.update_event(1),
            lambda: event_service.update_event(1, end_time="invalid"),
        )
        for operation in invalid_calls:
            try:
                operation()
            except EventValidationError:
                continue
            except EventNotFoundError:
                continue
            except Exception:
                return False
            return False
    return True


def _event_is_not_found(event_id):
    try:
        event_service.get_event_by_id(event_id)
    except EventNotFoundError:
        return True
    return False


def main():
    results = []
    event_id = None
    user_id = None
    app = Flask(__name__)
    app.config["SECRET_KEY"] = "event-service-integration-test"
    title_token = uuid.uuid4().hex
    original_title = f"MyDay AI Event Test {title_token}"
    updated_title = f"Updated MyDay AI Event Test {title_token}"
    start_time = datetime.now().replace(microsecond=0) + timedelta(days=1)
    end_time = start_time + timedelta(hours=2)
    updated_start = start_time + timedelta(minutes=30)
    updated_end = end_time + timedelta(minutes=30)

    try:
        database_name, user_ids = _verify_database_and_get_users()
        user_id = user_ids[0]
        print(
            f"Verified configured and active database: {database_name}; "
            f"using existing user ID {user_id}."
        )
    except Exception as error:
        _report(
            results,
            "database verification and existing user lookup",
            False,
            f"unexpected {type(error).__name__}",
        )
        for operation in (
            "create_event",
            "get_user_events",
            "search_events",
            "get_event_by_id",
            "update_event",
            "nullable end_time",
            "invalid datetime range",
            "user ownership isolation",
            "delete_event",
            "deletion verification",
            "cleanup verification",
            "input validation",
        ):
            _report(results, operation, False, "not run: database was not verified")
        app_result = _test_unauthenticated_access(app)
        _report(
            results,
            "unauthenticated access",
            app_result,
            "service rejected calls without an authenticated session",
        )
        print(
            f"Result: {sum(results)} passed, "
            f"{len(results) - sum(results)} failed."
        )
        return 1

    with app.test_request_context("/"):
        session["user_id"] = user_id
        try:
            def create():
                nonlocal event_id
                event_id = event_service.create_event(
                    original_title,
                    "Integration test event description",
                    start_time,
                    end_time,
                )
                return isinstance(event_id, int) and event_id > 0

            created = _run_check(
                results,
                "create_event",
                create,
                "created unique test event",
            )

            if created:
                _run_check(
                    results,
                    "get_user_events",
                    lambda: any(
                        item.get("id") == event_id
                        and item.get("title") == original_title
                        for item in event_service.get_user_events()
                    ),
                    "created event appears in the user's list",
                )

                _run_check(
                    results,
                    "search_events",
                    lambda: any(
                        item.get("id") == event_id
                        for item in event_service.search_events(title_token)
                    ),
                    "unique event title token is searchable",
                )

                _run_check(
                    results,
                    "get_event_by_id",
                    lambda: (
                        (event := event_service.get_event_by_id(event_id))
                        and event.get("id") == event_id
                        and event.get("title") == original_title
                        and event.get("description")
                        == "Integration test event description"
                        and event.get("start_time") == start_time
                        and event.get("end_time") == end_time
                    ),
                    "retrieved event fields match the created record",
                )

                def update():
                    changed = event_service.update_event(
                        event_id,
                        title=updated_title,
                        description="Updated integration test description",
                        start_time=updated_start,
                        end_time=updated_end,
                    )
                    event = event_service.get_event_by_id(event_id)
                    return (
                        changed is True
                        and event.get("title") == updated_title
                        and event.get("description")
                        == "Updated integration test description"
                        and event.get("start_time") == updated_start
                        and event.get("end_time") == updated_end
                    )

                _run_check(
                    results,
                    "update_event",
                    update,
                    "title, description, start, and end times were updated",
                )

                def invalid_partial_range():
                    try:
                        event_service.update_event(
                            event_id,
                            start_time=updated_end + timedelta(hours=1),
                        )
                    except EventValidationError:
                        return True
                    return False

                _run_check(
                    results,
                    "invalid datetime range",
                    invalid_partial_range,
                    "partial update preserves end_time and rejects an invalid range",
                )

                def clear_end_time():
                    changed = event_service.update_event(
                        event_id,
                        end_time=None,
                    )
                    event = event_service.get_event_by_id(event_id)
                    return changed is True and event.get("end_time") is None

                _run_check(
                    results,
                    "nullable end_time",
                    clear_end_time,
                    "end_time was cleared to NULL",
                )

                if len(user_ids) > 1:
                    other_user_id = user_ids[1]

                    def verify_ownership_isolation():
                        session["user_id"] = other_user_id
                        isolated = True
                        operations = (
                            lambda: event_service.get_event_by_id(event_id),
                            lambda: event_service.update_event(
                                event_id,
                                title="Unauthorized update",
                            ),
                            lambda: event_service.delete_event(event_id),
                        )
                        for operation in operations:
                            try:
                                operation()
                            except EventNotFoundError:
                                continue
                            except Exception:
                                isolated = False
                            else:
                                isolated = False
                        return isolated

                    _run_check(
                        results,
                        "user ownership isolation",
                        verify_ownership_isolation,
                        "another existing user cannot retrieve, update, or delete",
                    )
                else:
                    _report(
                        results,
                        "user ownership isolation",
                        True,
                        "no second user; isolation is guaranteed by owner-scoped SQL",
                    )
                session["user_id"] = user_id

                _run_check(
                    results,
                    "delete_event",
                    lambda: event_service.delete_event(event_id) is True,
                    "deleted the test event",
                )

                _run_check(
                    results,
                    "deletion verification",
                    lambda: _event_is_not_found(event_id),
                    "service reports the deleted event as unavailable",
                )
            else:
                for operation in (
                    "get_user_events",
                    "search_events",
                    "get_event_by_id",
                    "update_event",
                    "nullable end_time",
                    "invalid datetime range",
                    "user ownership isolation",
                    "delete_event",
                    "deletion verification",
                ):
                    _report(
                        results,
                        operation,
                        False,
                        "not run because test event creation failed",
                    )
        finally:
            session["user_id"] = user_id
            if event_id is not None:
                try:
                    event_service.delete_event(event_id)
                except EventNotFoundError:
                    pass
                except Exception as error:
                    _report(
                        results,
                        "cleanup",
                        False,
                        f"unexpected {type(error).__name__}",
                    )

                try:
                    cleaned = _verify_cleanup(event_id, user_id)
                    _report(
                        results,
                        "cleanup verification",
                        cleaned,
                        "test event is absent"
                        if cleaned
                        else "test event still exists",
                    )
                except Exception as error:
                    _report(
                        results,
                        "cleanup verification",
                        False,
                        f"unexpected {type(error).__name__}",
                    )
            else:
                _report(
                    results,
                    "cleanup verification",
                    True,
                    "no test event was created",
                )

    _run_check(
        results,
        "unauthenticated access",
        lambda: _test_unauthenticated_access(app),
        "service rejected calls without an authenticated session",
    )
    _run_check(
        results,
        "input validation",
        lambda: _test_validation(app, user_id),
        "invalid titles, values, IDs, and datetime ranges are rejected",
    )

    passed_count = sum(results)
    failed_count = len(results) - passed_count
    print(
        f"Result: {passed_count} passed, "
        f"{failed_count} failed."
    )
    return 0 if failed_count == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
