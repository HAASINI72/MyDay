from datetime import datetime

from flask import Blueprint, jsonify, request, session

from services.event_service import (
    AuthenticationRequiredError,
    EventDatabaseError,
    EventNotFoundError,
    EventServiceError,
    EventValidationError,
    create_event,
    delete_event,
    get_event_by_id,
    get_user_events,
    search_events,
    update_event,
)

events_bp = Blueprint("events", __name__)


def _is_authenticated():
    return bool(session.get("user_id"))


def _json_body():
    if not request.is_json:
        return None, (jsonify(error="A JSON request is required."), 415)

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return None, (jsonify(error="A JSON object is required."), 400)
    return data, None


def _parse_event_datetime(value):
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


def _serialize_event(event):
    serialized = dict(event)
    for key, value in serialized.items():
        if isinstance(value, datetime):
            serialized[key] = value.isoformat()
    return serialized


def _serialize_events(events):
    return [_serialize_event(event) for event in events]


def _validate_event_range(start_time, end_time):
    if end_time is not None and end_time < start_time:
        return False
    return True


def _service_error_response(error):
    if isinstance(error, AuthenticationRequiredError):
        return jsonify(error="Authentication is required."), 401
    if isinstance(error, EventValidationError):
        return jsonify(error=str(error)), 400
    if isinstance(error, EventNotFoundError):
        return jsonify(error="Event not found."), 404
    if isinstance(error, EventDatabaseError):
        return jsonify(error="Events are temporarily unavailable."), 503
    if isinstance(error, EventServiceError):
        return jsonify(error="The event operation could not be completed."), 503
    raise TypeError("Expected an Event Service error.")


@events_bp.get("/api/events")
def list_events():
    if not _is_authenticated():
        return jsonify(error="Authentication is required."), 401

    search_query = request.args.get("search", "").strip()
    try:
        events = (
            search_events(search_query)
            if search_query
            else get_user_events()
        )
        return jsonify(events=_serialize_events(events))
    except EventServiceError as error:
        return _service_error_response(error)


@events_bp.post("/api/events")
def create():
    if not _is_authenticated():
        return jsonify(error="Authentication is required."), 401

    data, error_response = _json_body()
    if error_response:
        return error_response
    allowed_fields = {"title", "description", "start_time", "end_time"}
    if set(data) - allowed_fields:
        return jsonify(error="Unsupported event fields were provided."), 400
    if "title" not in data or "start_time" not in data:
        return jsonify(error="Title and start_time are required."), 400
    if not isinstance(data["title"], str):
        return jsonify(error="Title must be text."), 400
    if "description" in data and data["description"] is not None and not isinstance(
        data["description"], str
    ):
        return jsonify(error="Description must be text or null."), 400

    try:
        start_time = _parse_event_datetime(data["start_time"])
    except ValueError:
        return jsonify(error="start_time must be a valid local ISO 8601 datetime."), 400

    end_time = None
    if "end_time" in data and data["end_time"] is not None:
        try:
            end_time = _parse_event_datetime(data["end_time"])
        except ValueError:
            return jsonify(error="end_time must be a valid local ISO 8601 datetime."), 400
    if not _validate_event_range(start_time, end_time):
        return jsonify(error="Event end time cannot be earlier than start time."), 400

    try:
        event_id = create_event(
            data["title"],
            data.get("description"),
            start_time,
            end_time,
        )
        event = get_event_by_id(event_id)
        return jsonify(event=_serialize_event(event)), 201
    except EventServiceError as error:
        return _service_error_response(error)


@events_bp.get("/api/events/<int:event_id>")
def get_event(event_id):
    if not _is_authenticated():
        return jsonify(error="Authentication is required."), 401

    try:
        event = get_event_by_id(event_id)
        return jsonify(event=_serialize_event(event))
    except EventServiceError as error:
        return _service_error_response(error)


@events_bp.patch("/api/events/<int:event_id>")
def patch_event(event_id):
    if not _is_authenticated():
        return jsonify(error="Authentication is required."), 401

    data, error_response = _json_body()
    if error_response:
        return error_response
    allowed_fields = {"title", "description", "start_time", "end_time"}
    if set(data) - allowed_fields:
        return jsonify(error="Unsupported event fields were provided."), 400
    if not data:
        return jsonify(error="At least one event field must be provided."), 400
    if "title" in data and not isinstance(data["title"], str):
        return jsonify(error="Title must be text."), 400
    if "description" in data and data["description"] is not None and not isinstance(
        data["description"], str
    ):
        return jsonify(error="Description must be text or null."), 400

    if "start_time" in data:
        try:
            data["start_time"] = _parse_event_datetime(data["start_time"])
        except ValueError:
            return jsonify(error="start_time must be a valid local ISO 8601 datetime."), 400
    if "end_time" in data and data["end_time"] is not None:
        try:
            data["end_time"] = _parse_event_datetime(data["end_time"])
        except ValueError:
            return jsonify(error="end_time must be a valid local ISO 8601 datetime."), 400

    try:
        update_event(event_id, **data)
        event = get_event_by_id(event_id)
        return jsonify(event=_serialize_event(event))
    except EventServiceError as error:
        return _service_error_response(error)


@events_bp.delete("/api/events/<int:event_id>")
def remove_event(event_id):
    if not _is_authenticated():
        return jsonify(error="Authentication is required."), 401

    data, error_response = _json_body()
    if error_response:
        return error_response
    if data.get("confirm") is not True:
        return jsonify(error="Explicit confirmation is required to delete an event."), 400

    try:
        delete_event(event_id)
        return jsonify(deleted=True, message="Event deleted successfully.")
    except EventServiceError as error:
        return _service_error_response(error)
