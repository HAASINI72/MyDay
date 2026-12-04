from datetime import datetime

from flask import Blueprint, jsonify, request, session

from services.reminder_service import (
    AuthenticationRequiredError,
    ReminderDatabaseError,
    ReminderNotFoundError,
    ReminderServiceError,
    ReminderValidationError,
    complete_reminder,
    create_reminder,
    delete_reminder,
    get_reminder_by_id,
    get_user_reminders,
    search_reminders,
    update_reminder,
)

reminders_bp = Blueprint("reminders", __name__)


def _is_authenticated():
    return bool(session.get("user_id"))


def _json_body():
    if not request.is_json:
        return None, (jsonify(error="A JSON request is required."), 415)

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return None, (jsonify(error="A JSON object is required."), 400)
    return data, None


def _parse_reminder_datetime(value):
    if (
        not isinstance(value, str)
        or ("T" not in value and " " not in value)
    ):
        raise ValueError
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as error:
        raise ValueError from error
    if parsed.tzinfo is not None and parsed.utcoffset() is not None:
        raise ValueError
    return parsed


def _serialize_reminder(reminder):
    serialized = dict(reminder)
    for key, value in serialized.items():
        if isinstance(value, datetime):
            serialized[key] = value.isoformat()
    return serialized


def _serialize_reminders(reminders):
    return [_serialize_reminder(reminder) for reminder in reminders]


def _service_error_response(error):
    if isinstance(error, AuthenticationRequiredError):
        return jsonify(error="Authentication is required."), 401
    if isinstance(error, ReminderValidationError):
        return jsonify(error=str(error)), 400
    if isinstance(error, ReminderNotFoundError):
        return jsonify(error="Reminder not found."), 404
    if isinstance(error, ReminderDatabaseError):
        return jsonify(error="Reminders are temporarily unavailable."), 503
    if isinstance(error, ReminderServiceError):
        return jsonify(error="The reminder operation could not be completed."), 503
    raise TypeError("Expected a Reminder Service error.")


@reminders_bp.get("/api/reminders")
def list_reminders():
    if not _is_authenticated():
        return jsonify(error="Authentication is required."), 401

    search_query = request.args.get("search", "").strip()
    try:
        reminders = (
            search_reminders(search_query)
            if search_query
            else get_user_reminders()
        )
        return jsonify(reminders=_serialize_reminders(reminders))
    except ReminderServiceError as error:
        return _service_error_response(error)


@reminders_bp.post("/api/reminders")
def create():
    if not _is_authenticated():
        return jsonify(error="Authentication is required."), 401

    data, error_response = _json_body()
    if error_response:
        return error_response
    if set(data) - {"title", "description", "reminder_at"}:
        return jsonify(error="Only title, description, and reminder_at are accepted."), 400
    if "title" not in data or "reminder_at" not in data:
        return jsonify(error="Title and reminder_at are required."), 400
    if not isinstance(data["title"], str):
        return jsonify(error="Title must be text."), 400
    if "description" in data and data["description"] is not None and not isinstance(
        data["description"], str
    ):
        return jsonify(error="Description must be text or null."), 400
    try:
        reminder_at = _parse_reminder_datetime(data["reminder_at"])
    except ValueError:
        return jsonify(error="reminder_at must be a valid local ISO 8601 datetime."), 400

    try:
        reminder_id = create_reminder(
            data["title"],
            data.get("description"),
            reminder_at,
        )
        reminder = get_reminder_by_id(reminder_id)
        return jsonify(reminder=_serialize_reminder(reminder)), 201
    except ReminderServiceError as error:
        return _service_error_response(error)


@reminders_bp.get("/api/reminders/<int:reminder_id>")
def get_reminder(reminder_id):
    if not _is_authenticated():
        return jsonify(error="Authentication is required."), 401

    try:
        reminder = get_reminder_by_id(reminder_id)
        return jsonify(reminder=_serialize_reminder(reminder))
    except ReminderServiceError as error:
        return _service_error_response(error)


@reminders_bp.patch("/api/reminders/<int:reminder_id>")
def patch_reminder(reminder_id):
    if not _is_authenticated():
        return jsonify(error="Authentication is required."), 401

    data, error_response = _json_body()
    if error_response:
        return error_response
    allowed_fields = {"title", "description", "reminder_at", "status"}
    if set(data) - allowed_fields:
        return jsonify(error="Unsupported reminder fields were provided."), 400
    if not data:
        return jsonify(error="At least one reminder field must be provided."), 400
    if "title" in data and not isinstance(data["title"], str):
        return jsonify(error="Title must be text."), 400
    if "description" in data and data["description"] is not None and not isinstance(
        data["description"], str
    ):
        return jsonify(error="Description must be text or null."), 400
    if "status" in data and not isinstance(data["status"], str):
        return jsonify(error="Status must be text."), 400
    if "reminder_at" in data:
        try:
            data["reminder_at"] = _parse_reminder_datetime(data["reminder_at"])
        except ValueError:
            return jsonify(error="reminder_at must be a valid local ISO 8601 datetime."), 400

    try:
        update_reminder(reminder_id, **data)
        reminder = get_reminder_by_id(reminder_id)
        return jsonify(reminder=_serialize_reminder(reminder))
    except ReminderServiceError as error:
        return _service_error_response(error)


@reminders_bp.patch("/api/reminders/<int:reminder_id>/complete")
def mark_reminder_completed(reminder_id):
    if not _is_authenticated():
        return jsonify(error="Authentication is required."), 401

    try:
        complete_reminder(reminder_id)
        reminder = get_reminder_by_id(reminder_id)
        return jsonify(reminder=_serialize_reminder(reminder))
    except ReminderServiceError as error:
        return _service_error_response(error)


@reminders_bp.delete("/api/reminders/<int:reminder_id>")
def remove_reminder(reminder_id):
    if not _is_authenticated():
        return jsonify(error="Authentication is required."), 401

    data, error_response = _json_body()
    if error_response:
        return error_response
    if data.get("confirm") is not True:
        return jsonify(error="Explicit confirmation is required to delete a reminder."), 400

    try:
        delete_reminder(reminder_id)
        return jsonify(deleted=True, message="Reminder deleted successfully.")
    except ReminderServiceError as error:
        return _service_error_response(error)
