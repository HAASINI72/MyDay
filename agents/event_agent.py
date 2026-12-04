import logging
import re
from datetime import date, datetime, time

from google.genai import types

from services import event_service
from services.event_service import (
    AuthenticationRequiredError,
    EventDatabaseError,
    EventNotFoundError,
    EventServiceError,
    EventValidationError,
)

logger = logging.getLogger(__name__)


class EventDeletionConfirmationRequired(Exception):
    """Signals that the user must confirm a pending event deletion."""

    def __init__(self, event_id, title):
        self.event_id = event_id
        self.title = title
        super().__init__("Event deletion requires explicit confirmation.")


def _object_schema(properties, required=()):
    return types.Schema(
        type="OBJECT",
        properties=properties,
        required=list(required),
    )


def _string_schema(description):
    return types.Schema(type="STRING", description=description)


_EVENT_ID_SCHEMA = types.Schema(
    type="INTEGER",
    description="The ID of an event belonging to the signed-in user.",
)

EVENT_FUNCTION_DECLARATIONS = [
    types.FunctionDeclaration(
        name="create_event",
        description="Create an event for the signed-in user.",
        parameters=_object_schema(
            {
                "title": _string_schema("Required event title."),
                "description": _string_schema(
                    "Optional event description. It may be null."
                ),
                "start_time": _string_schema(
                    "Required timezone-free local datetime in ISO 8601 format."
                ),
                "end_time": _string_schema(
                    "Optional timezone-free local end datetime."
                ),
            },
            required=("title", "start_time"),
        ),
    ),
    types.FunctionDeclaration(
        name="get_user_events",
        description="List all events belonging to the signed-in user.",
        parameters=_object_schema({}),
    ),
    types.FunctionDeclaration(
        name="search_events",
        description="Search the signed-in user's event titles and descriptions.",
        parameters=_object_schema(
            {
                "query": _string_schema(
                    "A non-empty phrase to search for."
                )
            },
            required=("query",),
        ),
    ),
    types.FunctionDeclaration(
        name="get_event_by_id",
        description="Retrieve one event belonging to the signed-in user.",
        parameters=_object_schema(
            {"event_id": _EVENT_ID_SCHEMA},
            required=("event_id",),
        ),
    ),
    types.FunctionDeclaration(
        name="update_event",
        description=(
            "Update fields on an event belonging to the signed-in user."
        ),
        parameters=_object_schema(
            {
                "event_id": _EVENT_ID_SCHEMA,
                "title": _string_schema("New event title."),
                "description": _string_schema(
                    "New description. Use null to clear it."
                ),
                "start_time": _string_schema(
                    "New timezone-free local start datetime."
                ),
                "end_time": _string_schema(
                    "New timezone-free local end datetime or null."
                ),
            },
            required=("event_id",),
        ),
    ),
    types.FunctionDeclaration(
        name="delete_event",
        description=(
            "Request deletion of an owned event. Deletion requires "
            "explicit user confirmation."
        ),
        parameters=_object_schema(
            {"event_id": _EVENT_ID_SCHEMA},
            required=("event_id",),
        ),
    ),
]

_DECLARATIONS_BY_NAME = {
    declaration.name: declaration
    for declaration in EVENT_FUNCTION_DECLARATIONS
}


def _validate_event_id(value):
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        raise ValueError


def _validate_title(value):
    if not isinstance(value, str):
        raise ValueError
    title = value.strip()
    if not title or len(title) > 255:
        raise ValueError


def _validate_description(value):
    if value is not None and not isinstance(value, str):
        raise ValueError


def _validate_datetime(value, required=False):
    if value is None:
        if required:
            raise ValueError
        return None
    if not isinstance(value, str):
        raise ValueError
    if re.fullmatch(
        r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d{1,6})?)?",
        value,
    ) is None:
        raise ValueError
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as error:
        raise ValueError from error
    if parsed.tzinfo is not None and parsed.utcoffset() is not None:
        raise ValueError
    return parsed


def validate_event_arguments(name, arguments):
    """Strictly validate and normalize an Event tool call."""
    if not isinstance(name, str) or name not in _DECLARATIONS_BY_NAME:
        raise ValueError
    if not isinstance(arguments, dict):
        raise ValueError

    declaration = _DECLARATIONS_BY_NAME[name]
    allowed = set(declaration.parameters.properties)
    required = set(declaration.parameters.required or [])
    if set(arguments) - allowed or required - set(arguments):
        raise ValueError

    args = dict(arguments)
    if name == "create_event":
        _validate_title(args["title"])
        if "description" in args:
            _validate_description(args["description"])
        args["start_time"] = _validate_datetime(
            args["start_time"],
            required=True,
        )
        if "end_time" in args:
            args["end_time"] = _validate_datetime(args["end_time"])
        else:
            args["end_time"] = None
        args.setdefault("description", None)
    elif name == "search_events":
        query = args["query"]
        if not isinstance(query, str) or not query.strip():
            raise ValueError
        args["query"] = query.strip()
    elif name in {
        "get_event_by_id",
        "delete_event",
    }:
        _validate_event_id(args["event_id"])
    elif name == "update_event":
        _validate_event_id(args["event_id"])
        fields = set(args) - {"event_id"}
        if not fields:
            raise ValueError
        if "title" in args:
            _validate_title(args["title"])
        if "description" in args:
            _validate_description(args["description"])
        if "start_time" in args:
            args["start_time"] = _validate_datetime(
                args["start_time"],
                required=True,
            )
        if "end_time" in args:
            args["end_time"] = _validate_datetime(args["end_time"])

    if "start_time" in args and "end_time" in args:
        start_time = args["start_time"]
        end_time = args["end_time"]
        if end_time is not None and end_time < start_time:
            raise ValueError

    return args


def _json_compatible(value):
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, dict):
        return {key: _json_compatible(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_compatible(item) for item in value]
    return value


def _event_service_error(error):
    if isinstance(error, EventNotFoundError):
        return "That event could not be found or is unavailable."
    if isinstance(error, EventValidationError):
        return "One or more event details are invalid."
    if isinstance(error, AuthenticationRequiredError):
        return "Your session is no longer valid. Please sign in again."
    if isinstance(error, EventDatabaseError):
        return "Event storage is temporarily unavailable."
    return "The event operation could not be completed."


def dispatch_event_tool_call(name, arguments):
    """Validate and dispatch an allow-listed Event tool."""
    if not isinstance(name, str) or name not in _DECLARATIONS_BY_NAME:
        return {"ok": False, "error": "That event action is not available."}

    try:
        args = validate_event_arguments(name, arguments)
    except (KeyError, TypeError, ValueError):
        return {
            "ok": False,
            "error": "Some event details are missing or invalid.",
        }

    try:
        if name == "create_event":
            result = event_service.create_event(**args)
        elif name == "get_user_events":
            result = event_service.get_user_events()
        elif name == "search_events":
            result = event_service.search_events(**args)
        elif name == "get_event_by_id":
            result = event_service.get_event_by_id(**args)
        elif name == "update_event":
            result = event_service.update_event(**args)
        else:
            event = event_service.get_event_by_id(args["event_id"])
            title = event.get("title")
            if not isinstance(title, str) or not title:
                title = "this event"
            raise EventDeletionConfirmationRequired(
                args["event_id"],
                title,
            )
    except EventDeletionConfirmationRequired:
        raise
    except EventServiceError as error:
        return {"ok": False, "error": _event_service_error(error)}
    except Exception:
        logger.exception("Unexpected event tool failure for %s.", name)
        return {
            "ok": False,
            "error": "The event operation could not be completed.",
        }

    if name == "create_event" and (
        not isinstance(result, int)
        or isinstance(result, bool)
        or result < 1
    ):
        return {"ok": False, "error": "The event could not be created."}
    if name in {"get_user_events", "search_events"}:
        if not isinstance(result, list):
            return {"ok": False, "error": "Events could not be loaded."}
    if name == "get_event_by_id" and not isinstance(result, dict):
        return {"ok": False, "error": "The event could not be loaded."}
    if name == "update_event" and result is not True:
        return {"ok": False, "error": "The event could not be updated."}

    return {"ok": True, "result": _json_compatible(result)}


def confirm_event_deletion(event_id):
    """Delete after chat confirmation, rechecking ownership."""
    try:
        _validate_event_id(event_id)
        result = event_service.delete_event(event_id)
    except (TypeError, ValueError):
        return {"ok": False, "message": "That event could not be deleted."}
    except EventServiceError as error:
        return {"ok": False, "message": _event_service_error(error)}
    except Exception:
        logger.exception("Unexpected confirmed event deletion failure.")
        return {
            "ok": False,
            "message": "The event could not be deleted right now.",
        }

    if result is not True:
        return {"ok": False, "message": "That event could not be deleted."}
    return {"ok": True}
