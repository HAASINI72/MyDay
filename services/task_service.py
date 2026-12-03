import logging
from datetime import date, datetime, time

from flask import session
from mysql.connector import Error

from config.database import get_db_connection

logger = logging.getLogger(__name__)

PRIORITIES = {"Low", "Medium", "High"}
STATUSES = {"Pending", "In Progress", "Completed"}
_UNSET = object()


class TaskServiceError(Exception):
    """Base class for task service errors."""


class AuthenticationRequiredError(TaskServiceError):
    """Raised when a task operation has no authenticated user session."""


class TaskValidationError(TaskServiceError):
    """Raised when task input is invalid."""


class TaskNotFoundError(TaskServiceError):
    """Raised when a task does not exist for the authenticated user."""


class TaskDatabaseError(TaskServiceError):
    """Raised when a task database operation fails."""


def _get_authenticated_user_id():
    """Return the user ID from Flask's session or reject unauthenticated calls."""
    try:
        user_id = session.get("user_id")
    except RuntimeError as error:
        raise AuthenticationRequiredError(
            "An authenticated Flask session is required."
        ) from error

    if not isinstance(user_id, int) or isinstance(user_id, bool) or user_id < 1:
        raise AuthenticationRequiredError(
            "An authenticated Flask session is required."
        )
    return user_id


def _validate_task_id(task_id):
    if not isinstance(task_id, int) or isinstance(task_id, bool) or task_id < 1:
        raise TaskValidationError("Task ID must be a positive integer.")


def _validate_title(title):
    if not isinstance(title, str) or not title.strip():
        raise TaskValidationError("Task title is required.")

    title = title.strip()
    if len(title) > 255:
        raise TaskValidationError("Task title must be 255 characters or fewer.")
    return title


def _validate_description(description):
    if description is None:
        return None
    if not isinstance(description, str):
        raise TaskValidationError("Task description must be text.")
    return description.strip() or None


def _validate_enum_value(value, valid_values, field_name, optional=False):
    if optional and (value is None or value == ""):
        return None
    if not isinstance(value, str) or value not in valid_values:
        choices = ", ".join(sorted(valid_values))
        raise TaskValidationError(
            f"{field_name} must be one of: {choices}."
        )
    return value


def _validate_due_date(value):
    if value is None:
        return None
    if isinstance(value, str):
        value = value.strip()
        if not value:
            return None
        try:
            return date.fromisoformat(value)
        except ValueError as error:
            raise TaskValidationError(
                "Due date must use YYYY-MM-DD format."
            ) from error
    if isinstance(value, datetime):
        raise TaskValidationError("Due date must be a date, not a datetime.")
    if isinstance(value, date):
        return value
    raise TaskValidationError("Due date must be a date or YYYY-MM-DD string.")


def _validate_due_time(value):
    if value is None:
        return None
    if isinstance(value, str):
        value = value.strip()
        if not value:
            return None
        try:
            parsed_time = time.fromisoformat(value)
        except ValueError as error:
            raise TaskValidationError(
                "Due time must use HH:MM or HH:MM:SS format."
            ) from error
        if parsed_time.tzinfo is not None:
            raise TaskValidationError("Due time must not include a timezone.")
        return parsed_time
    if isinstance(value, time):
        if value.tzinfo is not None:
            raise TaskValidationError("Due time must not include a timezone.")
        return value
    raise TaskValidationError("Due time must be a time or ISO-formatted string.")


def _get_connection(operation):
    connection = get_db_connection()
    if connection is None:
        logger.error("Database connection unavailable during task %s.", operation)
        raise TaskDatabaseError("Task storage is temporarily unavailable.")
    return connection


def _log_database_error(operation, error):
    logger.error(
        "Database error during task %s (errno=%s, SQLSTATE=%s).",
        operation,
        error.errno,
        error.sqlstate,
    )


def _rollback(connection, operation):
    try:
        connection.rollback()
    except Error as error:
        _log_database_error(f"{operation} rollback", error)


def _close_database_resources(connection, cursor):
    try:
        if cursor is not None:
            cursor.close()
    finally:
        connection.close()


def create_task(
    title,
    description=None,
    priority="Medium",
    due_date=None,
    due_time=None,
):
    """Create a Pending task for the user in the current Flask session.

    Returns the new task ID. Optional due dates and times may be ISO-formatted
    strings or Python date/time values.
    """
    user_id = _get_authenticated_user_id()
    title = _validate_title(title)
    description = _validate_description(description)
    priority = _validate_enum_value(priority, PRIORITIES, "Priority")
    due_date = _validate_due_date(due_date)
    due_time = _validate_due_time(due_time)

    connection = _get_connection("creation")
    cursor = None
    try:
        cursor = connection.cursor()
        cursor.execute(
            """
            INSERT INTO tasks
                (user_id, title, description, priority, status, due_date, due_time)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            """,
            (
                user_id,
                title,
                description,
                priority,
                "Pending",
                due_date,
                due_time,
            ),
        )
        task_id = cursor.lastrowid
        connection.commit()
        return task_id
    except Error as error:
        _rollback(connection, "creation")
        _log_database_error("creation", error)
        raise TaskDatabaseError("Task could not be created.") from error
    finally:
        _close_database_resources(connection, cursor)


def get_user_tasks(status=None, priority=None):
    """Return tasks belonging to the current user, optionally filtered."""
    user_id = _get_authenticated_user_id()
    status = _validate_enum_value(
        status, STATUSES, "Status", optional=True
    )
    priority = _validate_enum_value(
        priority, PRIORITIES, "Priority", optional=True
    )

    query = """
        SELECT id, title, description, priority, status, due_date, due_time, created_at
        FROM tasks
        WHERE user_id = %s
    """
    parameters = [user_id]
    if status is not None:
        query += " AND status = %s"
        parameters.append(status)
    if priority is not None:
        query += " AND priority = %s"
        parameters.append(priority)
    query += " ORDER BY created_at DESC, id DESC"

    connection = _get_connection("listing")
    cursor = None
    try:
        cursor = connection.cursor(dictionary=True)
        cursor.execute(query, tuple(parameters))
        return cursor.fetchall()
    except Error as error:
        _log_database_error("listing", error)
        raise TaskDatabaseError("Tasks could not be loaded.") from error
    finally:
        _close_database_resources(connection, cursor)


def update_task(
    task_id,
    title=_UNSET,
    description=_UNSET,
    priority=_UNSET,
    due_date=_UNSET,
    due_time=_UNSET,
    status=_UNSET,
):
    """Update provided fields on a task owned by the current user.

    Omitted fields are left unchanged. Pass ``None`` for description, due date,
    or due time to clear that optional value. Returns True when the task exists
    and the update is applied.
    """
    user_id = _get_authenticated_user_id()
    _validate_task_id(task_id)

    updates = {}
    if title is not _UNSET:
        updates["title"] = _validate_title(title)
    if description is not _UNSET:
        updates["description"] = _validate_description(description)
    if priority is not _UNSET:
        updates["priority"] = _validate_enum_value(
            priority, PRIORITIES, "Priority"
        )
    if due_date is not _UNSET:
        updates["due_date"] = _validate_due_date(due_date)
    if due_time is not _UNSET:
        updates["due_time"] = _validate_due_time(due_time)
    if status is not _UNSET:
        updates["status"] = _validate_enum_value(status, STATUSES, "Status")
    if not updates:
        raise TaskValidationError("At least one task field must be provided.")

    assignments = ", ".join(f"{field} = %s" for field in updates)
    parameters = [*updates.values(), task_id, user_id]
    connection = _get_connection("update")
    cursor = None
    try:
        cursor = connection.cursor()
        cursor.execute(
            f"UPDATE tasks SET {assignments} WHERE id = %s AND user_id = %s",
            tuple(parameters),
        )

        if cursor.rowcount == 0:
            cursor.execute(
                "SELECT id FROM tasks WHERE id = %s AND user_id = %s LIMIT 1",
                (task_id, user_id),
            )
            if cursor.fetchone() is None:
                raise TaskNotFoundError("Task was not found.")

        connection.commit()
        return True
    except Error as error:
        _rollback(connection, "update")
        _log_database_error("update", error)
        raise TaskDatabaseError("Task could not be updated.") from error
    finally:
        _close_database_resources(connection, cursor)


def complete_task(task_id):
    """Mark a task owned by the current user as Completed."""
    return update_task(task_id, status="Completed")


def delete_task(task_id):
    """Delete a task only when it belongs to the current user."""
    user_id = _get_authenticated_user_id()
    _validate_task_id(task_id)

    connection = _get_connection("deletion")
    cursor = None
    try:
        cursor = connection.cursor()
        cursor.execute(
            "DELETE FROM tasks WHERE id = %s AND user_id = %s",
            (task_id, user_id),
        )
        if cursor.rowcount == 0:
            raise TaskNotFoundError("Task was not found.")

        connection.commit()
        return True
    except Error as error:
        _rollback(connection, "deletion")
        _log_database_error("deletion", error)
        raise TaskDatabaseError("Task could not be deleted.") from error
    finally:
        _close_database_resources(connection, cursor)
