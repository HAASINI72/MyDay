import logging
import os
import traceback

from flask import Blueprint, jsonify, request, session
from mysql.connector import Error

from agents.task_agent import (
    TaskDeletionConfirmationRequired,
    TaskToolExecutionError,
    confirm_task_deletion,
)
from agents.note_agent import (
    NoteDeletionConfirmationRequired,
    confirm_note_deletion,
)
from agents.reminder_agent import (
    ReminderDeletionConfirmationRequired,
    confirm_reminder_deletion,
)
from agents.event_agent import (
    EventDeletionConfirmationRequired,
    confirm_event_deletion,
)
from config.database import get_db_connection
from services.gemini_service import (
    GeminiConfigurationError,
    GeminiRequestError,
    GeminiResponseError,
    generate_reply,
)

chat_bp = Blueprint("chat", __name__)
logger = logging.getLogger(__name__)
HISTORY_LIMIT = 12
MAX_MESSAGE_LENGTH = 4000
PENDING_DELETE_SESSION_KEY = "pending_task_deletion"
PENDING_NOTE_DELETE_SESSION_KEY = "pending_note_deletion"
PENDING_REMINDER_DELETE_SESSION_KEY = "pending_reminder_deletion"
PENDING_EVENT_DELETE_SESSION_KEY = "pending_event_deletion"


class DatabaseUnavailableError(Exception):
    """Raised when a database connection cannot be established."""


def _log_database_error(operation, error):
    logger.error(
        "Database error during chat %s (errno=%s, SQLSTATE=%s).",
        operation,
        error.errno,
        error.sqlstate,
    )


def _redact_sensitive_values(text):
    sensitive_values = [
        value
        for name, value in os.environ.items()
        if value
        and any(
            marker in name.upper()
            for marker in (
                "_KEY",
                "SECRET",
                "PASSWORD",
                "TOKEN",
                "CREDENTIAL",
                "AUTH",
                "_USER",
                "USERNAME",
            )
        )
    ]
    for value in sorted(sensitive_values, key=len, reverse=True):
        text = text.replace(value, "[REDACTED]")
    return text


def _log_gemini_error(error):
    original_error = error.__cause__ or error
    status_code = getattr(original_error, "code", None)
    if status_code is None:
        response = getattr(original_error, "response", None)
        status_code = getattr(response, "status_code", None)

    message = getattr(original_error, "message", None)
    if not isinstance(message, str) or not message:
        message = str(original_error)

    formatted_traceback = "".join(
        traceback.format_exception(
            type(error), error, error.__traceback__
        )
    )
    logger.error(
        "Gemini request failed (exception=%s, HTTP status=%s, message=%s).\n%s",
        type(original_error).__name__,
        status_code if status_code is not None else "unavailable",
        _redact_sensitive_values(message),
        _redact_sensitive_values(formatted_traceback),
    )


def _close_database_resources(connection, cursor):
    try:
        if cursor is not None:
            cursor.close()
    finally:
        connection.close()


def _recent_history(cursor, user_id):
    cursor.execute(
        """
        SELECT role, message
        FROM conversations
        WHERE user_id = %s
        ORDER BY id DESC
        LIMIT %s
        """,
        (user_id, HISTORY_LIMIT),
    )
    rows = cursor.fetchall()
    return [
        {"role": role, "message": message}
        for role, message in reversed(rows)
    ]


def _load_history(user_id):
    connection = get_db_connection()
    if connection is None:
        raise DatabaseUnavailableError

    cursor = None
    try:
        cursor = connection.cursor()
        return _recent_history(cursor, user_id)
    finally:
        _close_database_resources(connection, cursor)


def _load_history_and_save_user_message(user_id, message):
    connection = get_db_connection()
    if connection is None:
        raise DatabaseUnavailableError

    cursor = None
    try:
        cursor = connection.cursor()
        history = _recent_history(cursor, user_id)
        cursor.execute(
            """
            INSERT INTO conversations (user_id, role, message)
            VALUES (%s, %s, %s)
            """,
            (user_id, "user", message),
        )
        connection.commit()
        return history
    finally:
        _close_database_resources(connection, cursor)


def _save_assistant_message(user_id, message):
    connection = get_db_connection()
    if connection is None:
        raise DatabaseUnavailableError

    cursor = None
    try:
        cursor = connection.cursor()
        cursor.execute(
            """
            INSERT INTO conversations (user_id, role, message)
            VALUES (%s, %s, %s)
            """,
            (user_id, "assistant", message),
        )
        connection.commit()
    finally:
        _close_database_resources(connection, cursor)


def _pending_deletion_prompt(pending):
    return (
        f"Do you want me to delete “{pending['title']}” "
        f"(task ID {pending['task_id']})? Reply exactly "
        f"`confirm delete {pending['task_id']}` to confirm, or `cancel`."
    )


def _read_pending_deletion():
    pending = session.get(PENDING_DELETE_SESSION_KEY)
    if pending is None:
        return None
    if (
        not isinstance(pending, dict)
        or not isinstance(pending.get("task_id"), int)
        or isinstance(pending.get("task_id"), bool)
        or pending["task_id"] < 1
        or not isinstance(pending.get("title"), str)
    ):
        session.pop(PENDING_DELETE_SESSION_KEY, None)
        return None
    return pending


def _pending_note_deletion_prompt(pending):
    return (
        f"Do you want me to delete “{pending['title']}” "
        f"(note ID {pending['note_id']})? Reply exactly "
        f"`confirm delete note {pending['note_id']}` to confirm, or `cancel`."
    )


def _read_pending_note_deletion():
    pending = session.get(PENDING_NOTE_DELETE_SESSION_KEY)
    if pending is None:
        return None
    if (
        not isinstance(pending, dict)
        or not isinstance(pending.get("note_id"), int)
        or isinstance(pending.get("note_id"), bool)
        or pending["note_id"] < 1
        or not isinstance(pending.get("title"), str)
    ):
        session.pop(PENDING_NOTE_DELETE_SESSION_KEY, None)
        return None
    return pending


def _pending_reminder_deletion_prompt(pending):
    return (
        f"Do you want me to delete “{pending['title']}” "
        f"(reminder ID {pending['reminder_id']})? Reply exactly "
        f"`confirm delete reminder {pending['reminder_id']}` to confirm, "
        "or `cancel`."
    )


def _read_pending_reminder_deletion():
    pending = session.get(PENDING_REMINDER_DELETE_SESSION_KEY)
    if pending is None:
        return None
    if (
        not isinstance(pending, dict)
        or not isinstance(pending.get("reminder_id"), int)
        or isinstance(pending.get("reminder_id"), bool)
        or pending["reminder_id"] < 1
        or not isinstance(pending.get("title"), str)
    ):
        session.pop(PENDING_REMINDER_DELETE_SESSION_KEY, None)
        return None
    return pending


def _pending_event_deletion_prompt(pending):
    return (
        f"Do you want me to delete “{pending['title']}” "
        f"(event ID {pending['event_id']})? Reply exactly "
        f"`confirm delete event {pending['event_id']}` to confirm, "
        "or `cancel`."
    )


def _read_pending_event_deletion():
    pending = session.get(PENDING_EVENT_DELETE_SESSION_KEY)
    if pending is None:
        return None
    if (
        not isinstance(pending, dict)
        or not isinstance(pending.get("event_id"), int)
        or isinstance(pending.get("event_id"), bool)
        or pending["event_id"] < 1
        or not isinstance(pending.get("title"), str)
    ):
        session.pop(PENDING_EVENT_DELETE_SESSION_KEY, None)
        return None
    return pending


@chat_bp.route("/api/chat", methods=["GET", "POST"])
def chat():
    user_id = session.get("user_id")
    if not user_id:
        return jsonify(error="Please log in to use the AI assistant."), 401

    if request.method == "GET":
        try:
            messages = _load_history(user_id)
        except DatabaseUnavailableError:
            return jsonify(error="Conversation history is temporarily unavailable."), 503
        except Error as error:
            _log_database_error("history lookup", error)
            return jsonify(error="Conversation history is temporarily unavailable."), 503
        return jsonify(messages=messages)

    if not request.is_json:
        return jsonify(error="A JSON request is required."), 415

    data = request.get_json(silent=True)
    if not isinstance(data, dict) or not isinstance(data.get("message"), str):
        return jsonify(error="Enter a message to continue."), 400

    message = data["message"].strip()
    if not message:
        return jsonify(error="Enter a message to continue."), 400
    if len(message) > MAX_MESSAGE_LENGTH:
        return jsonify(error="Messages must be 4000 characters or fewer."), 400

    try:
        history = _load_history_and_save_user_message(user_id, message)
    except DatabaseUnavailableError:
        return jsonify(error="Your message could not be saved right now."), 503
    except Error as error:
        _log_database_error("saving user message", error)
        return jsonify(error="Your message could not be saved right now."), 503

    history.append({"role": "user", "message": message})
    pending_deletion = _read_pending_deletion()
    pending_note_deletion = _read_pending_note_deletion()
    pending_reminder_deletion = _read_pending_reminder_deletion()
    pending_event_deletion = _read_pending_event_deletion()
    if pending_deletion is not None:
        pending_task_id = pending_deletion["task_id"]
        if message.casefold() == "cancel":
            session.pop(PENDING_DELETE_SESSION_KEY, None)
            reply = f"Deletion cancelled for “{pending_deletion['title']}”."
        elif message.casefold() == f"confirm delete {pending_task_id}".casefold():
            session.pop(PENDING_DELETE_SESSION_KEY, None)
            deletion = confirm_task_deletion(pending_task_id)
            if deletion["ok"]:
                reply = f"Deleted “{pending_deletion['title']}”."
            else:
                reply = deletion["message"]
        else:
            reply = _pending_deletion_prompt(pending_deletion)
    elif pending_note_deletion is not None:
        pending_note_id = pending_note_deletion["note_id"]
        if message.casefold() == "cancel":
            session.pop(PENDING_NOTE_DELETE_SESSION_KEY, None)
            reply = (
                f"Deletion cancelled for “{pending_note_deletion['title']}”."
            )
        elif message.casefold() == f"confirm delete note {pending_note_id}":
            session.pop(PENDING_NOTE_DELETE_SESSION_KEY, None)
            deletion = confirm_note_deletion(pending_note_id)
            if deletion.get("ok") is True:
                reply = f"Deleted note “{pending_note_deletion['title']}”."
            else:
                reply = deletion.get(
                    "message",
                    "The note could not be deleted right now.",
                )
        else:
            reply = _pending_note_deletion_prompt(pending_note_deletion)
    elif pending_reminder_deletion is not None:
        pending_reminder_id = pending_reminder_deletion["reminder_id"]
        if message.casefold() == "cancel":
            session.pop(PENDING_REMINDER_DELETE_SESSION_KEY, None)
            reply = (
                "Deletion cancelled for "
                f"“{pending_reminder_deletion['title']}”."
            )
        elif (
            message.casefold()
            == f"confirm delete reminder {pending_reminder_id}".casefold()
        ):
            session.pop(PENDING_REMINDER_DELETE_SESSION_KEY, None)
            deletion = confirm_reminder_deletion(pending_reminder_id)
            if deletion.get("ok") is True:
                reply = (
                    "Deleted reminder "
                    f"“{pending_reminder_deletion['title']}”."
                )
            else:
                reply = deletion.get(
                    "message",
                    "The reminder could not be deleted right now.",
                )
        else:
            reply = _pending_reminder_deletion_prompt(
                pending_reminder_deletion
            )
    elif pending_event_deletion is not None:
        pending_event_id = pending_event_deletion["event_id"]
        if message.casefold() == "cancel":
            session.pop(PENDING_EVENT_DELETE_SESSION_KEY, None)
            reply = (
                "Deletion cancelled for "
                f"“{pending_event_deletion['title']}”."
            )
        elif (
            message.casefold()
            == f"confirm delete event {pending_event_id}".casefold()
        ):
            session.pop(PENDING_EVENT_DELETE_SESSION_KEY, None)
            deletion = confirm_event_deletion(pending_event_id)
            if deletion.get("ok") is True:
                reply = (
                    "Deleted event "
                    f"“{pending_event_deletion['title']}”."
                )
            else:
                reply = deletion.get(
                    "message",
                    "The event could not be deleted right now.",
                )
        else:
            reply = _pending_event_deletion_prompt(
                pending_event_deletion
            )
    else:
        try:
            reply = generate_reply(history)
        except TaskDeletionConfirmationRequired as confirmation:
            if (
                PENDING_NOTE_DELETE_SESSION_KEY in session
                or PENDING_REMINDER_DELETE_SESSION_KEY in session
                or PENDING_EVENT_DELETE_SESSION_KEY in session
            ):
                reply = "Please resolve the existing deletion confirmation first."
            else:
                pending_deletion = {
                    "task_id": confirmation.task_id,
                    "title": confirmation.title,
                }
                session[PENDING_DELETE_SESSION_KEY] = pending_deletion
                reply = _pending_deletion_prompt(pending_deletion)
        except NoteDeletionConfirmationRequired as confirmation:
            if (
                PENDING_DELETE_SESSION_KEY in session
                or PENDING_REMINDER_DELETE_SESSION_KEY in session
                or PENDING_EVENT_DELETE_SESSION_KEY in session
            ):
                reply = "Please resolve the existing deletion confirmation first."
            else:
                pending_note_deletion = {
                    "note_id": confirmation.note_id,
                    "title": confirmation.title,
                }
                session[PENDING_NOTE_DELETE_SESSION_KEY] = pending_note_deletion
                reply = _pending_note_deletion_prompt(pending_note_deletion)
        except ReminderDeletionConfirmationRequired as confirmation:
            if (
                PENDING_DELETE_SESSION_KEY in session
                or PENDING_NOTE_DELETE_SESSION_KEY in session
                or PENDING_EVENT_DELETE_SESSION_KEY in session
            ):
                reply = "Please resolve the existing deletion confirmation first."
            else:
                pending_reminder_deletion = {
                    "reminder_id": confirmation.reminder_id,
                    "title": confirmation.title,
                }
                session[PENDING_REMINDER_DELETE_SESSION_KEY] = (
                    pending_reminder_deletion
                )
                reply = _pending_reminder_deletion_prompt(
                    pending_reminder_deletion
                )
        except EventDeletionConfirmationRequired as confirmation:
            if (
                PENDING_DELETE_SESSION_KEY in session
                or PENDING_NOTE_DELETE_SESSION_KEY in session
                or PENDING_REMINDER_DELETE_SESSION_KEY in session
            ):
                reply = "Please resolve the existing deletion confirmation first."
            else:
                pending_event_deletion = {
                    "event_id": confirmation.event_id,
                    "title": confirmation.title,
                }
                session[PENDING_EVENT_DELETE_SESSION_KEY] = (
                    pending_event_deletion
                )
                reply = _pending_event_deletion_prompt(
                    pending_event_deletion
                )
        except TaskToolExecutionError as error:
            reply = str(error)
        except GeminiConfigurationError:
            logger.error(
                "Gemini is unavailable because its environment settings are missing."
            )
            return jsonify(
                error="MyDay AI is temporarily unavailable. Please try again later."
            ), 503
        except GeminiRequestError as error:
            _log_gemini_error(error)
            return jsonify(
                error="I couldn't get a response just now. Please try again."
            ), 502
        except GeminiResponseError:
            logger.error("Gemini returned an empty or invalid text response.")
            return jsonify(
                error="I couldn't understand the response. Please try again."
            ), 502

    try:
        _save_assistant_message(user_id, reply)
    except DatabaseUnavailableError:
        return jsonify(error="The response could not be saved. Please try again."), 503
    except Error as error:
        _log_database_error("saving assistant response", error)
        return jsonify(error="The response could not be saved. Please try again."), 503

    return jsonify(response=reply)
