import logging
import re
from datetime import date, datetime, time

from google.genai import types

from services import reminder_service
from services.reminder_service import (
    AuthenticationRequiredError,
    ReminderDatabaseError,
    ReminderNotFoundError,
    ReminderServiceError,
    ReminderValidationError,
)

logger = logging.getLogger(__name__)

REMINDER_STATUSES = {"Pending", "Completed"}


class ReminderDeletionConfirmationRequired(Exception):
    """Signals that the user must confirm a pending reminder deletion."""

    def __init__(self, reminder_id, title):
        self.reminder_id = reminder_id
        self.title = title
        super().__init__("Reminder deletion requires explicit confirmation.")


def _object_schema(properties, required=()):
    return types.Schema(
        type="OBJECT",
        properties=properties,
        required=list(required),
    )


def _string_schema(description, enum=None):
    values = {"type": "STRING", "description": description}
    if enum is not None:
        values["enum"] = sorted(enum)
    return types.Schema(**values)


_REMINDER_ID_SCHEMA = types.Schema(
    type="INTEGER",
    description="The ID of a reminder belonging to the signed-in user.",
)

REMINDER_FUNCTION_DECLARATIONS = [
    types.FunctionDeclaration(
        name="create_reminder",
        description="Create a reminder for the signed-in user.",
        parameters=_object_schema(
            {
                "title": _string_schema("Required reminder title."),
                "description": _string_schema(
                    "Optional reminder description. It may be null."
                ),
                "reminder_at": _string_schema(
                    "Reminder datetime in ISO 8601 local datetime format."
                ),
            },
            required=("title", "reminder_at"),
        ),
    ),
    types.FunctionDeclaration(
        name="get_user_reminders",
        description="List all reminders belonging to the signed-in user.",
        parameters=_object_schema({}),
    ),
    types.FunctionDeclaration(
        name="search_reminders",
        description="Search reminder titles and descriptions.",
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
        name="get_reminder_by_id",
        description="Retrieve one reminder belonging to the signed-in user.",
        parameters=_object_schema(
            {"reminder_id": _REMINDER_ID_SCHEMA},
            required=("reminder_id",),
        ),
    ),
    types.FunctionDeclaration(
        name="update_reminder",
        description=(
            "Update fields on a reminder belonging to the signed-in user."
        ),
        parameters=_object_schema(
            {
                "reminder_id": _REMINDER_ID_SCHEMA,
                "title": _string_schema("New reminder title."),
                "description": _string_schema(
                    "New description. Use null to clear it."
                ),
                "reminder_at": _string_schema(
                    "New ISO 8601 local datetime."
                ),
                "status": _string_schema(
                    "New reminder status.",
                    enum=REMINDER_STATUSES,
                ),
            },
            required=("reminder_id",),
        ),
    ),
    types.FunctionDeclaration(
        name="complete_reminder",
        description="Mark a reminder belonging to the signed-in user Completed.",
        parameters=_object_schema(
            {"reminder_id": _REMINDER_ID_SCHEMA},
            required=("reminder_id",),
        ),
    ),
    types.FunctionDeclaration(
        name="delete_reminder",
        description=(
            "Request deletion of an owned reminder. Deletion requires "
            "explicit user confirmation."
        ),
        parameters=_object_schema(
            {"reminder_id": _REMINDER_ID_SCHEMA},
            required=("reminder_id",),
        ),
    ),
]

_DECLARATIONS_BY_NAME = {
    declaration.name: declaration
    for declaration in REMINDER_FUNCTION_DECLARATIONS
}


def _validate_reminder_id(value):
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


def _validate_datetime(value):
    if not isinstance(value, str):
        raise ValueError
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d{1,6})?)?", value) is None:
        raise ValueError
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as error:
        raise ValueError from error
    if parsed.tzinfo is not None and parsed.utcoffset() is not None:
        raise ValueError
    return parsed


def validate_reminder_arguments(name, arguments):
    """Validate a declared Reminder tool and normalize arguments."""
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
    if name == "create_reminder":
        _validate_title(args["title"])
        if "description" in args:
            _validate_description(args["description"])
        args["reminder_at"] = _validate_datetime(args["reminder_at"])
        args.setdefault("description", None)
    elif name == "get_user_reminders":
        pass
    elif name == "search_reminders":
        query = args["query"]
        if not isinstance(query, str) or not query.strip():
            raise ValueError
        args["query"] = query.strip()
    elif name in {
        "get_reminder_by_id",
        "complete_reminder",
        "delete_reminder",
    }:
        _validate_reminder_id(args["reminder_id"])
    elif name == "update_reminder":
        _validate_reminder_id(args["reminder_id"])
        fields = set(args) - {"reminder_id"}
        if not fields:
            raise ValueError
        if "title" in args:
            _validate_title(args["title"])
        if "description" in args:
            _validate_description(args["description"])
        if "reminder_at" in args:
            args["reminder_at"] = _validate_datetime(args["reminder_at"])
        if "status" in args and args["status"] not in REMINDER_STATUSES:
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


def _reminder_service_error(error):
    if isinstance(error, ReminderNotFoundError):
        return "That reminder could not be found or is unavailable."
    if isinstance(error, ReminderValidationError):
        return "One or more reminder details are invalid."
    if isinstance(error, AuthenticationRequiredError):
        return "Your session is no longer valid. Please sign in again."
    if isinstance(error, ReminderDatabaseError):
        return "Reminder storage is temporarily unavailable."
    return "The reminder operation could not be completed."


def dispatch_reminder_tool_call(name, arguments):
    """Validate and dispatch an allow-listed Reminder tool."""
    if not isinstance(name, str) or name not in _DECLARATIONS_BY_NAME:
        return {"ok": False, "error": "That reminder action is not available."}

    try:
        args = validate_reminder_arguments(name, arguments)
    except (KeyError, TypeError, ValueError):
        return {
            "ok": False,
            "error": "Some reminder details are missing or invalid.",
        }

    try:
        if name == "create_reminder":
            result = reminder_service.create_reminder(**args)
        elif name == "get_user_reminders":
            result = reminder_service.get_user_reminders()
        elif name == "search_reminders":
            result = reminder_service.search_reminders(**args)
        elif name == "get_reminder_by_id":
            result = reminder_service.get_reminder_by_id(**args)
        elif name == "update_reminder":
            result = reminder_service.update_reminder(**args)
        elif name == "complete_reminder":
            result = reminder_service.complete_reminder(**args)
        else:
            reminder = reminder_service.get_reminder_by_id(
                args["reminder_id"]
            )
            title = reminder.get("title")
            if not isinstance(title, str) or not title:
                title = "this reminder"
            raise ReminderDeletionConfirmationRequired(
                args["reminder_id"],
                title,
            )
    except ReminderDeletionConfirmationRequired:
        raise
    except ReminderServiceError as error:
        return {"ok": False, "error": _reminder_service_error(error)}
    except Exception:
        logger.exception("Unexpected reminder tool failure for %s.", name)
        return {
            "ok": False,
            "error": "The reminder operation could not be completed.",
        }

    if name == "create_reminder" and (
        not isinstance(result, int)
        or isinstance(result, bool)
        or result < 1
    ):
        return {"ok": False, "error": "The reminder could not be created."}
    if name == "get_user_reminders" or name == "search_reminders":
        if not isinstance(result, list):
            return {"ok": False, "error": "Reminders could not be loaded."}
    if name == "get_reminder_by_id" and not isinstance(result, dict):
        return {"ok": False, "error": "The reminder could not be loaded."}
    if name in {"update_reminder", "complete_reminder"} and result is not True:
        return {
            "ok": False,
            "error": "The reminder operation could not be completed.",
        }

    return {"ok": True, "result": _json_compatible(result)}


def confirm_reminder_deletion(reminder_id):
    """Delete after chat confirmation, rechecking ownership through the service."""
    try:
        _validate_reminder_id(reminder_id)
        result = reminder_service.delete_reminder(reminder_id)
    except (TypeError, ValueError):
        return {"ok": False, "message": "That reminder could not be deleted."}
    except ReminderServiceError as error:
        return {
            "ok": False,
            "message": _reminder_service_error(error),
        }
    except Exception:
        logger.exception("Unexpected confirmed reminder deletion failure.")
        return {
            "ok": False,
            "message": "The reminder could not be deleted right now.",
        }

    if result is not True:
        return {"ok": False, "message": "That reminder could not be deleted."}
    return {"ok": True}
