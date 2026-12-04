import logging
from datetime import datetime

from flask import session
from mysql.connector import Error

from config.database import get_db_connection

logger = logging.getLogger(__name__)

STATUSES = {"Pending", "Completed"}
_UNSET = object()


class ReminderServiceError(Exception):
    """Base class for reminder service errors."""


class AuthenticationRequiredError(ReminderServiceError):
    """Raised when a reminder operation has no authenticated user session."""


class ReminderValidationError(ReminderServiceError):
    """Raised when reminder input is invalid."""


class ReminderNotFoundError(ReminderServiceError):
    """Raised when a reminder does not exist for the authenticated user."""


class ReminderDatabaseError(ReminderServiceError):
    """Raised when a reminder database operation fails."""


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


def _validate_reminder_id(reminder_id):
    if (
        not isinstance(reminder_id, int)
        or isinstance(reminder_id, bool)
        or reminder_id < 1
    ):
        raise ReminderValidationError(
            "Reminder ID must be a positive integer."
        )


def _validate_title(title):
    if not isinstance(title, str) or not title.strip():
        raise ReminderValidationError("Reminder title is required.")

    title = title.strip()
    if len(title) > 255:
        raise ReminderValidationError(
            "Reminder title must be 255 characters or fewer."
        )
    return title


def _validate_description(description):
    if description is None:
        return None
    if not isinstance(description, str):
        raise ReminderValidationError("Reminder description must be text.")
    return description.strip() or None


def _validate_reminder_at(reminder_at):
    if not isinstance(reminder_at, datetime):
        raise ReminderValidationError(
            "Reminder time must be a valid datetime."
        )
    if reminder_at.tzinfo is not None and reminder_at.utcoffset() is not None:
        raise ReminderValidationError(
            "Reminder time must not include a timezone."
        )
    return reminder_at


def _validate_status(status):
    if not isinstance(status, str) or status not in STATUSES:
        raise ReminderValidationError(
            "Reminder status must be Pending or Completed."
        )
    return status


def _validate_search_query(query):
    if not isinstance(query, str) or not query.strip():
        raise ReminderValidationError("Search query is required.")
    return query.strip()


def _get_connection(operation):
    connection = get_db_connection()
    if connection is None:
        logger.error(
            "Database connection unavailable during reminder %s.", operation
        )
        raise ReminderDatabaseError(
            "Reminder storage is temporarily unavailable."
        )
    return connection


def _log_database_error(operation, error):
    logger.error(
        "Database error during reminder %s (errno=%s, SQLSTATE=%s).",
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


def create_reminder(title, description, reminder_at):
    """Create a Pending reminder for the authenticated user and return its ID."""
    user_id = _get_authenticated_user_id()
    title = _validate_title(title)
    description = _validate_description(description)
    reminder_at = _validate_reminder_at(reminder_at)

    connection = _get_connection("creation")
    cursor = None
    try:
        cursor = connection.cursor()
        cursor.execute(
            """
            INSERT INTO reminders
                (user_id, title, description, reminder_at, status)
            VALUES (%s, %s, %s, %s, %s)
            """,
            (user_id, title, description, reminder_at, "Pending"),
        )
        reminder_id = cursor.lastrowid
        connection.commit()
        return reminder_id
    except Error as error:
        _rollback(connection, "creation")
        _log_database_error("creation", error)
        raise ReminderDatabaseError("Reminder could not be created.") from error
    finally:
        _close_database_resources(connection, cursor)


def get_user_reminders():
    """Return all reminders belonging to the authenticated user."""
    user_id = _get_authenticated_user_id()
    connection = _get_connection("listing")
    cursor = None
    try:
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            """
            SELECT id, title, description, reminder_at, status, created_at
            FROM reminders
            WHERE user_id = %s
            ORDER BY reminder_at ASC, id ASC
            """,
            (user_id,),
        )
        return cursor.fetchall()
    except Error as error:
        _log_database_error("listing", error)
        raise ReminderDatabaseError(
            "Reminders could not be loaded."
        ) from error
    finally:
        _close_database_resources(connection, cursor)


def search_reminders(query):
    """Search the authenticated user's reminder titles and descriptions."""
    user_id = _get_authenticated_user_id()
    query = _validate_search_query(query)
    search_pattern = f"%{query}%"

    connection = _get_connection("search")
    cursor = None
    try:
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            """
            SELECT id, title, description, reminder_at, status, created_at
            FROM reminders
            WHERE user_id = %s
              AND (title LIKE %s OR description LIKE %s)
            ORDER BY reminder_at ASC, id ASC
            """,
            (user_id, search_pattern, search_pattern),
        )
        return cursor.fetchall()
    except Error as error:
        _log_database_error("search", error)
        raise ReminderDatabaseError(
            "Reminders could not be searched."
        ) from error
    finally:
        _close_database_resources(connection, cursor)


def get_reminder_by_id(reminder_id):
    """Return one reminder belonging to the authenticated user."""
    user_id = _get_authenticated_user_id()
    _validate_reminder_id(reminder_id)

    connection = _get_connection("lookup")
    cursor = None
    try:
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            """
            SELECT id, title, description, reminder_at, status, created_at
            FROM reminders
            WHERE id = %s AND user_id = %s
            LIMIT 1
            """,
            (reminder_id, user_id),
        )
        reminder = cursor.fetchone()
        if reminder is None:
            raise ReminderNotFoundError("Reminder was not found.")
        return reminder
    except Error as error:
        _log_database_error("lookup", error)
        raise ReminderDatabaseError(
            "Reminder could not be loaded."
        ) from error
    finally:
        _close_database_resources(connection, cursor)


def update_reminder(
    reminder_id,
    *,
    title=_UNSET,
    description=_UNSET,
    reminder_at=_UNSET,
    status=_UNSET,
):
    """Update provided fields on a reminder owned by the current user.

    Omitted fields are left unchanged. Pass ``None`` to description to clear it.
    Returns True when the reminder exists and the update is applied.
    """
    user_id = _get_authenticated_user_id()
    _validate_reminder_id(reminder_id)

    updates = {}
    if title is not _UNSET:
        updates["title"] = _validate_title(title)
    if description is not _UNSET:
        updates["description"] = _validate_description(description)
    if reminder_at is not _UNSET:
        updates["reminder_at"] = _validate_reminder_at(reminder_at)
    if status is not _UNSET:
        updates["status"] = _validate_status(status)
    if not updates:
        raise ReminderValidationError(
            "At least one reminder field must be provided."
        )

    assignments = ", ".join(f"{field} = %s" for field in updates)
    parameters = [*updates.values(), reminder_id, user_id]
    connection = _get_connection("update")
    cursor = None
    try:
        cursor = connection.cursor()
        cursor.execute(
            f"UPDATE reminders SET {assignments} "
            "WHERE id = %s AND user_id = %s",
            tuple(parameters),
        )

        if cursor.rowcount == 0:
            cursor.execute(
                "SELECT id FROM reminders "
                "WHERE id = %s AND user_id = %s LIMIT 1",
                (reminder_id, user_id),
            )
            if cursor.fetchone() is None:
                raise ReminderNotFoundError("Reminder was not found.")

        connection.commit()
        return True
    except Error as error:
        _rollback(connection, "update")
        _log_database_error("update", error)
        raise ReminderDatabaseError("Reminder could not be updated.") from error
    finally:
        _close_database_resources(connection, cursor)


def complete_reminder(reminder_id):
    """Mark a reminder owned by the current user as Completed."""
    return update_reminder(reminder_id, status="Completed")


def delete_reminder(reminder_id):
    """Delete a reminder only when it belongs to the authenticated user."""
    user_id = _get_authenticated_user_id()
    _validate_reminder_id(reminder_id)

    connection = _get_connection("deletion")
    cursor = None
    try:
        cursor = connection.cursor()
        cursor.execute(
            "DELETE FROM reminders WHERE id = %s AND user_id = %s",
            (reminder_id, user_id),
        )
        if cursor.rowcount == 0:
            raise ReminderNotFoundError("Reminder was not found.")

        connection.commit()
        return True
    except Error as error:
        _rollback(connection, "deletion")
        _log_database_error("deletion", error)
        raise ReminderDatabaseError("Reminder could not be deleted.") from error
    finally:
        _close_database_resources(connection, cursor)
