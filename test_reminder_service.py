import os
import sys
import uuid
from datetime import datetime, timedelta

from dotenv import load_dotenv
from flask import Flask, session

from config.database import get_db_connection
from services import reminder_service
from services.reminder_service import (
    AuthenticationRequiredError,
    ReminderNotFoundError,
    ReminderValidationError,
)

load_dotenv()


def _report(results, operation, passed, detail):
    status = "PASS" if passed else "FAIL"
    print(f"{status}: {operation} - {detail}")
    results.append(passed)


def _verify_database_and_get_users():
    configured_database = os.getenv("DB_NAME")
    if configured_database != "myday_ai":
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
            raise RuntimeError(
                "The active MySQL database is not myday_ai."
            )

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


def _verify_cleanup(reminder_id, user_id):
    connection = get_db_connection()
    if connection is None:
        raise RuntimeError("Could not connect to verify reminder cleanup.")

    cursor = None
    try:
        cursor = connection.cursor()
        cursor.execute(
            "SELECT id FROM reminders WHERE id = %s AND user_id = %s LIMIT 1",
            (reminder_id, user_id),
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
        reminder_service.get_user_reminders,
        lambda: reminder_service.create_reminder(
            "Unauthenticated reminder",
            None,
            datetime.now(),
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


def _test_validation():
    invalid_calls = (
        lambda: reminder_service.create_reminder(
            "  ",
            None,
            datetime.now(),
        ),
        lambda: reminder_service.create_reminder(
            "x" * 256,
            None,
            datetime.now(),
        ),
        lambda: reminder_service.create_reminder(
            "Valid title",
            12,
            datetime.now(),
        ),
        lambda: reminder_service.create_reminder(
            "Valid title",
            None,
            "2026-12-05 09:00:00",
        ),
        lambda: reminder_service.update_reminder(1),
        lambda: reminder_service.update_reminder(1, status="Invalid"),
    )
    for operation in invalid_calls:
        try:
            operation()
        except ReminderValidationError:
            continue
        return False
    return True


def main():
    results = []
    reminder_id = None
    user_id = None
    app = Flask(__name__)
    app.config["SECRET_KEY"] = "reminder-service-integration-test"
    title_token = uuid.uuid4().hex
    original_title = f"MyDay AI Reminder Test {title_token}"
    updated_title = f"Updated MyDay AI Reminder Test {title_token}"
    original_time = datetime.now().replace(microsecond=0) + timedelta(days=1)
    updated_time = original_time + timedelta(hours=2)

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
            "create_reminder",
            "get_user_reminders",
            "search_reminders",
            "get_reminder_by_id",
            "update_reminder",
            "complete_reminder",
            "user ownership isolation",
            "delete_reminder",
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
        print(f"Result: {sum(results)} passed, {len(results) - sum(results)} failed.")
        return 1

    with app.test_request_context("/"):
        session["user_id"] = user_id
        try:
            def create():
                nonlocal reminder_id
                reminder_id = reminder_service.create_reminder(
                    original_title,
                    "Integration test reminder description",
                    original_time,
                )
                return isinstance(reminder_id, int) and reminder_id > 0

            created = _run_check(
                results,
                "create_reminder",
                create,
                "created unique test reminder",
            )

            if created:
                _run_check(
                    results,
                    "get_user_reminders",
                    lambda: any(
                        item.get("id") == reminder_id
                        and item.get("title") == original_title
                        for item in reminder_service.get_user_reminders()
                    ),
                    "created reminder appears in the user's list",
                )

                _run_check(
                    results,
                    "search_reminders",
                    lambda: any(
                        item.get("id") == reminder_id
                        for item in reminder_service.search_reminders(
                            title_token
                        )
                    ),
                    "unique reminder title token is searchable",
                )

                _run_check(
                    results,
                    "get_reminder_by_id",
                    lambda: (
                        (reminder := reminder_service.get_reminder_by_id(
                            reminder_id
                        ))
                        and reminder.get("id") == reminder_id
                        and reminder.get("title") == original_title
                        and reminder.get("description")
                        == "Integration test reminder description"
                        and reminder.get("reminder_at") == original_time
                        and reminder.get("status") == "Pending"
                    ),
                    "retrieved reminder fields match the created record",
                )

                def update():
                    changed = reminder_service.update_reminder(
                        reminder_id,
                        title=updated_title,
                        description="Updated integration test description",
                        reminder_at=updated_time,
                    )
                    reminder = reminder_service.get_reminder_by_id(reminder_id)
                    return (
                        changed is True
                        and reminder.get("title") == updated_title
                        and reminder.get("description")
                        == "Updated integration test description"
                        and reminder.get("reminder_at") == updated_time
                    )

                _run_check(
                    results,
                    "update_reminder",
                    update,
                    "title, description, and reminder time were updated",
                )

                def complete():
                    changed = reminder_service.complete_reminder(reminder_id)
                    reminder = reminder_service.get_reminder_by_id(reminder_id)
                    return (
                        changed is True
                        and reminder.get("status") == "Completed"
                    )

                _run_check(
                    results,
                    "complete_reminder",
                    complete,
                    "reminder status changed to Completed",
                )

                other_user_id = (
                    user_ids[1]
                    if len(user_ids) > 1
                    else user_id + 1
                )

                def verify_ownership_isolation():
                    session["user_id"] = other_user_id
                    isolated = True
                    for operation in (
                        lambda: reminder_service.get_reminder_by_id(reminder_id),
                        lambda: reminder_service.update_reminder(
                            reminder_id,
                            title="Unauthorized update",
                        ),
                        lambda: reminder_service.delete_reminder(reminder_id),
                    ):
                        try:
                            operation()
                        except ReminderNotFoundError:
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
                    "another session user cannot retrieve, update, or delete the reminder",
                )
                session["user_id"] = user_id

                _run_check(
                    results,
                    "delete_reminder",
                    lambda: reminder_service.delete_reminder(reminder_id) is True,
                    "deleted the test reminder",
                )

                _run_check(
                    results,
                    "deletion verification",
                    lambda: _reminder_is_not_found(reminder_id),
                    "service reports the deleted reminder as unavailable",
                )
            else:
                for operation in (
                    "get_user_reminders",
                    "search_reminders",
                    "get_reminder_by_id",
                    "update_reminder",
                    "complete_reminder",
                    "user ownership isolation",
                    "delete_reminder",
                    "deletion verification",
                ):
                    _report(
                        results,
                        operation,
                        False,
                        "not run because test reminder creation failed",
                    )
        finally:
            session["user_id"] = user_id
            if reminder_id is not None:
                try:
                    reminder_service.delete_reminder(reminder_id)
                except ReminderNotFoundError:
                    pass
                except Exception as error:
                    _report(
                        results,
                        "cleanup",
                        False,
                        f"unexpected {type(error).__name__}",
                    )

                try:
                    cleaned = _verify_cleanup(reminder_id, user_id)
                    _report(
                        results,
                        "cleanup verification",
                        cleaned,
                        "test reminder is absent"
                        if cleaned
                        else "test reminder still exists",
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
                    "no test reminder was created",
                )

    _run_check(
        results,
        "unauthenticated access",
        lambda: _test_unauthenticated_access(app),
        "service rejected calls without an authenticated session user",
    )
    with app.test_request_context("/"):
        session["user_id"] = user_id
        _run_check(
            results,
            "input validation",
            _test_validation,
            "invalid titles, descriptions, datetimes, updates, and statuses are rejected",
        )

    passed_count = sum(results)
    failed_count = len(results) - passed_count
    print(f"Result: {passed_count} passed, {failed_count} failed.")
    return 0 if failed_count == 0 else 1


def _reminder_is_not_found(reminder_id):
    try:
        reminder_service.get_reminder_by_id(reminder_id)
    except ReminderNotFoundError:
        return True
    return False


if __name__ == "__main__":
    sys.exit(main())
