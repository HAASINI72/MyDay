import logging
from datetime import datetime

from flask import session
from mysql.connector import Error

from config.database import get_db_connection

logger = logging.getLogger(__name__)
_UNSET = object()


class EventServiceError(Exception):
    """Base class for event service errors."""


class AuthenticationRequiredError(EventServiceError):
    """Raised when an event operation has no authenticated user session."""


class EventValidationError(EventServiceError):
    """Raised when event input is invalid."""


class EventNotFoundError(EventServiceError):
    """Raised when an event does not exist for the authenticated user."""


class EventDatabaseError(EventServiceError):
    """Raised when an event database operation fails."""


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


def _validate_event_id(event_id):
    if (
        not isinstance(event_id, int)
        or isinstance(event_id, bool)
        or event_id < 1
    ):
        raise EventValidationError("Event ID must be a positive integer.")


def _validate_title(title):
    if not isinstance(title, str) or not title.strip():
        raise EventValidationError("Event title is required.")

    title = title.strip()
    if len(title) > 255:
        raise EventValidationError(
            "Event title must be 255 characters or fewer."
        )
    return title


def _validate_description(description):
    if description is None:
        return None
    if not isinstance(description, str):
        raise EventValidationError("Event description must be text.")
    return description.strip() or None


def _validate_datetime(value, field_name, required=False):
    if value is None:
        if required:
            raise EventValidationError(
                f"{field_name} is required."
            )
        return None
    if not isinstance(value, datetime):
        raise EventValidationError(
            f"{field_name} must be a valid timezone-free datetime."
        )
    if value.tzinfo is not None and value.utcoffset() is not None:
        raise EventValidationError(
            f"{field_name} must not include a timezone."
        )
    return value


def _validate_time_range(start_time, end_time):
    if end_time is not None and end_time < start_time:
        raise EventValidationError(
            "Event end time cannot be earlier than its start time."
        )


def _validate_search_query(query):
    if not isinstance(query, str) or not query.strip():
        raise EventValidationError("Search query is required.")
    return query.strip()


def _get_connection(operation):
    connection = get_db_connection()
    if connection is None:
        logger.error(
            "Database connection unavailable during event %s.", operation
        )
        raise EventDatabaseError(
            "Event storage is temporarily unavailable."
        )
    return connection


def _log_database_error(operation, error):
    logger.error(
        "Database error during event %s (errno=%s, SQLSTATE=%s).",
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


def create_event(title, description, start_time, end_time=None):
    """Create an event for the authenticated user and return its ID."""
    user_id = _get_authenticated_user_id()
    title = _validate_title(title)
    description = _validate_description(description)
    start_time = _validate_datetime(
        start_time,
        "Start time",
        required=True,
    )
    end_time = _validate_datetime(end_time, "End time")
    _validate_time_range(start_time, end_time)

    connection = _get_connection("creation")
    cursor = None
    try:
        cursor = connection.cursor()
        cursor.execute(
            """
            INSERT INTO events
                (user_id, title, description, start_time, end_time)
            VALUES (%s, %s, %s, %s, %s)
            """,
            (user_id, title, description, start_time, end_time),
        )
        event_id = cursor.lastrowid
        connection.commit()
        return event_id
    except Error as error:
        _rollback(connection, "creation")
        _log_database_error("creation", error)
        raise EventDatabaseError("Event could not be created.") from error
    finally:
        _close_database_resources(connection, cursor)


def get_user_events():
    """Return all events belonging to the authenticated user."""
    user_id = _get_authenticated_user_id()
    connection = _get_connection("listing")
    cursor = None
    try:
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            """
            SELECT id, title, description, start_time, end_time, created_at
            FROM events
            WHERE user_id = %s
            ORDER BY start_time ASC, id ASC
            """,
            (user_id,),
        )
        return cursor.fetchall()
    except Error as error:
        _log_database_error("listing", error)
        raise EventDatabaseError("Events could not be loaded.") from error
    finally:
        _close_database_resources(connection, cursor)


def search_events(query):
    """Search the authenticated user's event titles and descriptions."""
    user_id = _get_authenticated_user_id()
    query = _validate_search_query(query)
    search_pattern = f"%{query}%"

    connection = _get_connection("search")
    cursor = None
    try:
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            """
            SELECT id, title, description, start_time, end_time, created_at
            FROM events
            WHERE user_id = %s
              AND (title LIKE %s OR description LIKE %s)
            ORDER BY start_time ASC, id ASC
            """,
            (user_id, search_pattern, search_pattern),
        )
        return cursor.fetchall()
    except Error as error:
        _log_database_error("search", error)
        raise EventDatabaseError("Events could not be searched.") from error
    finally:
        _close_database_resources(connection, cursor)


def get_event_by_id(event_id):
    """Return one event belonging to the authenticated user."""
    user_id = _get_authenticated_user_id()
    _validate_event_id(event_id)

    connection = _get_connection("lookup")
    cursor = None
    try:
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            """
            SELECT id, title, description, start_time, end_time, created_at
            FROM events
            WHERE id = %s AND user_id = %s
            LIMIT 1
            """,
            (event_id, user_id),
        )
        event = cursor.fetchone()
        if event is None:
            raise EventNotFoundError("Event was not found.")
        return event
    except Error as error:
        _log_database_error("lookup", error)
        raise EventDatabaseError("Event could not be loaded.") from error
    finally:
        _close_database_resources(connection, cursor)


def update_event(
    event_id,
    *,
    title=_UNSET,
    description=_UNSET,
    start_time=_UNSET,
    end_time=_UNSET,
):
    """Update provided fields on an event owned by the current user.

    Omitted fields are preserved. Pass ``None`` to end_time to clear it.
    Returns True when the event exists and the update is applied.
    """
    user_id = _get_authenticated_user_id()
    _validate_event_id(event_id)

    connection = _get_connection("update lookup")
    cursor = None
    try:
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            """
            SELECT start_time, end_time
            FROM events
            WHERE id = %s AND user_id = %s
            LIMIT 1
            """,
            (event_id, user_id),
        )
        existing = cursor.fetchone()
        if existing is None:
            raise EventNotFoundError("Event was not found.")

        updates = {}
        if title is not _UNSET:
            updates["title"] = _validate_title(title)
        if description is not _UNSET:
            updates["description"] = _validate_description(description)

        final_start = existing["start_time"]
        final_end = existing["end_time"]

        if start_time is not _UNSET:
            final_start = _validate_datetime(
                start_time,
                "Start time",
                required=True,
            )
        if end_time is not _UNSET:
            final_end = _validate_datetime(end_time, "End time")

        if start_time is not _UNSET:
            updates["start_time"] = final_start
        if end_time is not _UNSET:
            updates["end_time"] = final_end

        _validate_time_range(final_start, final_end)

        if not updates:
            raise EventValidationError(
                "At least one event field must be provided."
            )

        assignments = ", ".join(f"{field} = %s" for field in updates)
        parameters = [*updates.values(), event_id, user_id]
        cursor.execute(
            f"UPDATE events SET {assignments} "
            "WHERE id = %s AND user_id = %s",
            tuple(parameters),
        )
        if cursor.rowcount == 0:
            raise EventNotFoundError("Event was not found.")

        connection.commit()
        return True
    except Error as error:
        _rollback(connection, "update")
        _log_database_error("update", error)
        raise EventDatabaseError("Event could not be updated.") from error
    finally:
        _close_database_resources(connection, cursor)


def delete_event(event_id):
    """Delete an event only when it belongs to the authenticated user."""
    user_id = _get_authenticated_user_id()
    _validate_event_id(event_id)

    connection = _get_connection("deletion")
    cursor = None
    try:
        cursor = connection.cursor()
        cursor.execute(
            "DELETE FROM events WHERE id = %s AND user_id = %s",
            (event_id, user_id),
        )
        if cursor.rowcount == 0:
            raise EventNotFoundError("Event was not found.")

        connection.commit()
        return True
    except Error as error:
        _rollback(connection, "deletion")
        _log_database_error("deletion", error)
        raise EventDatabaseError("Event could not be deleted.") from error
    finally:
        _close_database_resources(connection, cursor)
