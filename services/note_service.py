import logging

from flask import session
from mysql.connector import Error

from config.database import get_db_connection

logger = logging.getLogger(__name__)


class NoteServiceError(Exception):
    """Base class for note service errors."""


class AuthenticationRequiredError(NoteServiceError):
    """Raised when a note operation has no authenticated user session."""


class NoteValidationError(NoteServiceError):
    """Raised when note input is invalid."""


class NoteNotFoundError(NoteServiceError):
    """Raised when a note does not exist for the authenticated user."""


class NoteDatabaseError(NoteServiceError):
    """Raised when a note database operation fails."""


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


def _validate_note_id(note_id):
    if not isinstance(note_id, int) or isinstance(note_id, bool) or note_id < 1:
        raise NoteValidationError("Note ID must be a positive integer.")


def _validate_title(title):
    if not isinstance(title, str) or not title.strip():
        raise NoteValidationError("Note title is required.")

    title = title.strip()
    if len(title) > 255:
        raise NoteValidationError("Note title must be 255 characters or fewer.")
    return title


def _validate_content(content):
    if not isinstance(content, str):
        raise NoteValidationError("Note content must be text.")
    return content


def _validate_search_query(query):
    if not isinstance(query, str) or not query.strip():
        raise NoteValidationError("Search query is required.")
    return query.strip()


def _get_connection(operation):
    connection = get_db_connection()
    if connection is None:
        logger.error("Database connection unavailable during note %s.", operation)
        raise NoteDatabaseError("Note storage is temporarily unavailable.")
    return connection


def _log_database_error(operation, error):
    logger.error(
        "Database error during note %s (errno=%s, SQLSTATE=%s).",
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


def create_note(title, content=""):
    """Create a note for the authenticated user and return its new ID."""
    user_id = _get_authenticated_user_id()
    title = _validate_title(title)
    content = _validate_content(content)

    connection = _get_connection("creation")
    cursor = None
    try:
        cursor = connection.cursor()
        cursor.execute(
            """
            INSERT INTO notes (user_id, title, content)
            VALUES (%s, %s, %s)
            """,
            (user_id, title, content),
        )
        note_id = cursor.lastrowid
        connection.commit()
        return note_id
    except Error as error:
        _rollback(connection, "creation")
        _log_database_error("creation", error)
        raise NoteDatabaseError("Note could not be created.") from error
    finally:
        _close_database_resources(connection, cursor)


def get_user_notes():
    """Return all notes belonging to the authenticated user."""
    user_id = _get_authenticated_user_id()
    connection = _get_connection("listing")
    cursor = None
    try:
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            """
            SELECT id, title, content, created_at, updated_at
            FROM notes
            WHERE user_id = %s
            ORDER BY updated_at DESC, id DESC
            """,
            (user_id,),
        )
        return cursor.fetchall()
    except Error as error:
        _log_database_error("listing", error)
        raise NoteDatabaseError("Notes could not be loaded.") from error
    finally:
        _close_database_resources(connection, cursor)


def search_notes(query):
    """Search the authenticated user's note titles and content."""
    user_id = _get_authenticated_user_id()
    query = _validate_search_query(query)
    search_pattern = f"%{query}%"

    connection = _get_connection("search")
    cursor = None
    try:
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            """
            SELECT id, title, content, created_at, updated_at
            FROM notes
            WHERE user_id = %s
              AND (title LIKE %s OR content LIKE %s)
            ORDER BY updated_at DESC, id DESC
            """,
            (user_id, search_pattern, search_pattern),
        )
        return cursor.fetchall()
    except Error as error:
        _log_database_error("search", error)
        raise NoteDatabaseError("Notes could not be searched.") from error
    finally:
        _close_database_resources(connection, cursor)


def get_note_by_id(note_id):
    """Return one note belonging to the authenticated user."""
    user_id = _get_authenticated_user_id()
    _validate_note_id(note_id)

    connection = _get_connection("lookup")
    cursor = None
    try:
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            """
            SELECT id, title, content, created_at, updated_at
            FROM notes
            WHERE id = %s AND user_id = %s
            LIMIT 1
            """,
            (note_id, user_id),
        )
        note = cursor.fetchone()
        if note is None:
            raise NoteNotFoundError("Note was not found.")
        return note
    except Error as error:
        _log_database_error("lookup", error)
        raise NoteDatabaseError("Note could not be loaded.") from error
    finally:
        _close_database_resources(connection, cursor)


def update_note(note_id, title=None, content=None):
    """Update provided note fields for the authenticated user.

    Omitted fields are left unchanged. An empty string is allowed for content.
    Returns True when the note exists and the update is applied.
    """
    user_id = _get_authenticated_user_id()
    _validate_note_id(note_id)

    updates = {}
    if title is not None:
        updates["title"] = _validate_title(title)
    if content is not None:
        updates["content"] = _validate_content(content)
    if not updates:
        raise NoteValidationError("At least one note field must be provided.")

    assignments = ", ".join(f"{field} = %s" for field in updates)
    parameters = [*updates.values(), note_id, user_id]
    connection = _get_connection("update")
    cursor = None
    try:
        cursor = connection.cursor()
        cursor.execute(
            f"UPDATE notes SET {assignments} "
            "WHERE id = %s AND user_id = %s",
            tuple(parameters),
        )

        if cursor.rowcount == 0:
            cursor.execute(
                "SELECT id FROM notes WHERE id = %s AND user_id = %s LIMIT 1",
                (note_id, user_id),
            )
            if cursor.fetchone() is None:
                raise NoteNotFoundError("Note was not found.")

        connection.commit()
        return True
    except Error as error:
        _rollback(connection, "update")
        _log_database_error("update", error)
        raise NoteDatabaseError("Note could not be updated.") from error
    finally:
        _close_database_resources(connection, cursor)


def delete_note(note_id):
    """Delete a note only when it belongs to the authenticated user."""
    user_id = _get_authenticated_user_id()
    _validate_note_id(note_id)

    connection = _get_connection("deletion")
    cursor = None
    try:
        cursor = connection.cursor()
        cursor.execute(
            "DELETE FROM notes WHERE id = %s AND user_id = %s",
            (note_id, user_id),
        )
        if cursor.rowcount == 0:
            raise NoteNotFoundError("Note was not found.")

        connection.commit()
        return True
    except Error as error:
        _rollback(connection, "deletion")
        _log_database_error("deletion", error)
        raise NoteDatabaseError("Note could not be deleted.") from error
    finally:
        _close_database_resources(connection, cursor)
