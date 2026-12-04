import logging
import re
from datetime import date, datetime, time

from google.genai import types

from services import task_service
from services.task_service import (
    AuthenticationRequiredError,
    TaskDatabaseError,
    TaskNotFoundError,
    TaskServiceError,
    TaskValidationError,
)

logger = logging.getLogger(__name__)

PRIORITIES = {"Low", "Medium", "High"}
STATUSES = {"Pending", "In Progress", "Completed"}


class TaskToolExecutionError(Exception):
    """Raised when a task tool cannot be safely executed."""


class TaskDeletionConfirmationRequired(Exception):
    """Signals that a user must confirm a pending task deletion."""

    def __init__(self, task_id, title):
        self.task_id = task_id
        self.title = title
        super().__init__("Task deletion requires explicit confirmation.")


def _object_schema(properties, required=()):
    return types.Schema(
        type="OBJECT",
        properties=properties,
        required=list(required),
    )


def _string_schema(description, enum=None):
    values = {
        "type": "STRING",
        "description": description,
    }
    if enum is not None:
        values["enum"] = sorted(enum)
    return types.Schema(**values)


_TASK_ID_SCHEMA = types.Schema(
    type="INTEGER",
    description="The ID of a task belonging to the signed-in user.",
)

TASK_FUNCTION_DECLARATIONS = [
    types.FunctionDeclaration(
        name="create_task",
        description=(
            "Create a task for the signed-in user. New tasks start as Pending."
        ),
        parameters=_object_schema(
            {
                "title": _string_schema("Required task title."),
                "description": _string_schema(
                    "Optional task description."
                ),
                "priority": _string_schema(
                    "Task priority; defaults to Medium.",
                    enum=PRIORITIES,
                ),
                "due_date": _string_schema(
                    "Optional due date in YYYY-MM-DD format.",
                ),
                "due_time": _string_schema(
                    "Optional due time in HH:MM or HH:MM:SS format.",
                ),
            },
            required=("title",),
        ),
    ),
    types.FunctionDeclaration(
        name="get_user_tasks",
        description=(
            "List the signed-in user's tasks, optionally filtered by status "
            "and priority."
        ),
        parameters=_object_schema(
            {
                "status": _string_schema(
                    "Optional task status filter.", enum=STATUSES
                ),
                "priority": _string_schema(
                    "Optional task priority filter.", enum=PRIORITIES
                ),
            }
        ),
    ),
    types.FunctionDeclaration(
        name="update_task",
        description=(
            "Update one or more fields on a task belonging to the signed-in "
            "user. At least one field besides task_id is required."
        ),
        parameters=_object_schema(
            {
                "task_id": _TASK_ID_SCHEMA,
                "title": _string_schema("New task title."),
                "description": _string_schema(
                    "New task description; an empty string clears it."
                ),
                "priority": _string_schema(
                    "New task priority.", enum=PRIORITIES
                ),
                "due_date": _string_schema(
                    "New due date in YYYY-MM-DD format; an empty string clears it."
                ),
                "due_time": _string_schema(
                    "New due time in HH:MM or HH:MM:SS format; an empty string clears it."
                ),
                "status": _string_schema(
                    "New task status.", enum=STATUSES
                ),
            },
            required=("task_id",),
        ),
    ),
    types.FunctionDeclaration(
        name="complete_task",
        description="Mark a task belonging to the signed-in user as Completed.",
        parameters=_object_schema(
            {"task_id": _TASK_ID_SCHEMA},
            required=("task_id",),
        ),
    ),
    types.FunctionDeclaration(
        name="delete_task",
        description=(
            "Request deletion of a task belonging to the signed-in user. "
            "Deletion is not performed until the user explicitly confirms."
        ),
        parameters=_object_schema(
            {"task_id": _TASK_ID_SCHEMA},
            required=("task_id",),
        ),
    ),
]

_DECLARATIONS_BY_NAME = {
    declaration.name: declaration
    for declaration in TASK_FUNCTION_DECLARATIONS
}


def _validate_task_id(value):
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        raise ValueError


def _validate_string(value, *, optional=False, nullable=False, max_length=None):
    if value is None and nullable:
        return
    if optional and value is None:
        return
    if not isinstance(value, str):
        raise ValueError
    if max_length is not None and len(value.strip()) > max_length:
        raise ValueError


def _validate_date(value):
    if value is None:
        return
    if value == "":
        return
    if (
        not isinstance(value, str)
        or re.fullmatch(r"\d{4}-\d{2}-\d{2}", value) is None
    ):
        raise ValueError
    date.fromisoformat(value)


def _validate_time(value):
    if value is None:
        return
    if value == "":
        return
    if (
        not isinstance(value, str)
        or re.fullmatch(r"\d{2}:\d{2}(?::\d{2})?", value) is None
    ):
        raise ValueError
    parsed_time = time.fromisoformat(value)
    if parsed_time.tzinfo is not None:
        raise ValueError


def _validate_arguments(name, arguments):
    if not isinstance(arguments, dict):
        raise ValueError

    declaration = _DECLARATIONS_BY_NAME[name]
    schema = declaration.parameters
    allowed = set(schema.properties)
    required = set(schema.required or [])
    if set(arguments) - allowed or required - set(arguments):
        raise ValueError

    args = dict(arguments)
    if name == "create_task":
        _validate_string(args["title"], max_length=255)
        if not args["title"].strip():
            raise ValueError
        _validate_string(args.get("description"), nullable=True)
        if "priority" in args and args["priority"] not in PRIORITIES:
            raise ValueError
        if "due_date" in args:
            _validate_date(args["due_date"])
        if "due_time" in args:
            _validate_time(args["due_time"])
        args.setdefault("description", None)
        args.setdefault("priority", "Medium")
        args.setdefault("due_date", None)
        args.setdefault("due_time", None)
    elif name == "get_user_tasks":
        if "status" in args and args["status"] not in STATUSES:
            raise ValueError
        if "priority" in args and args["priority"] not in PRIORITIES:
            raise ValueError
    elif name == "update_task":
        _validate_task_id(args["task_id"])
        fields = set(args) - {"task_id"}
        if not fields:
            raise ValueError
        if "title" in args:
            _validate_string(args["title"], max_length=255)
            if not args["title"].strip():
                raise ValueError
        if "description" in args:
            _validate_string(args["description"], nullable=True)
        if "priority" in args and args["priority"] not in PRIORITIES:
            raise ValueError
        if "due_date" in args:
            _validate_date(args["due_date"])
        if "due_time" in args:
            _validate_time(args["due_time"])
        if "status" in args and args["status"] not in STATUSES:
            raise ValueError
    else:
        _validate_task_id(args["task_id"])

    return args


def _json_compatible(value):
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, dict):
        return {key: _json_compatible(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_compatible(item) for item in value]
    return value


def _task_service_error(error):
    if isinstance(error, TaskNotFoundError):
        return "That task could not be found or is unavailable."
    if isinstance(error, TaskValidationError):
        return "One or more task details are invalid."
    if isinstance(error, AuthenticationRequiredError):
        return "Your session is no longer valid. Please sign in again."
    if isinstance(error, TaskDatabaseError):
        return "Task storage is temporarily unavailable."
    return "The task operation could not be completed."


def _find_owned_task(task_id):
    for task in task_service.get_user_tasks():
        if task.get("id") == task_id:
            return task
    raise TaskNotFoundError("Task was not found.")


def dispatch_tool_call(name, arguments):
    """Validate a Gemini call and dispatch only to the existing task service."""
    if not isinstance(name, str) or name not in _DECLARATIONS_BY_NAME:
        return {"ok": False, "error": "That task action is not available."}

    try:
        args = _validate_arguments(name, arguments)
    except (KeyError, TypeError, ValueError):
        return {
            "ok": False,
            "error": "Some task details are missing or invalid.",
        }

    try:
        if name == "create_task":
            result = task_service.create_task(**args)
        elif name == "get_user_tasks":
            result = task_service.get_user_tasks(**args)
        elif name == "update_task":
            result = task_service.update_task(**args)
        elif name == "complete_task":
            result = task_service.complete_task(**args)
        else:
            task = _find_owned_task(args["task_id"])
            title = task.get("title")
            if not isinstance(title, str) or not title:
                title = "this task"
            raise TaskDeletionConfirmationRequired(args["task_id"], title)
    except TaskDeletionConfirmationRequired:
        raise
    except TaskServiceError as error:
        return {"ok": False, "error": _task_service_error(error)}
    except Exception:
        logger.exception("Unexpected task tool failure for %s.", name)
        return {
            "ok": False,
            "error": "The task operation could not be completed.",
        }

    if name == "create_task" and (
        not isinstance(result, int) or isinstance(result, bool) or result < 1
    ):
        return {
            "ok": False,
            "error": "The task could not be created.",
        }
    if name in {"update_task", "complete_task"} and result is not True:
        return {
            "ok": False,
            "error": "The task operation could not be completed.",
        }
    if name == "get_user_tasks" and not isinstance(result, list):
        return {
            "ok": False,
            "error": "Tasks could not be loaded.",
        }

    return {"ok": True, "result": _json_compatible(result)}


def dispatch_task_listing_calls(function_calls):
    """Coalesce compatible list calls into one user-scoped task query."""
    try:
        arguments = [
            _validate_arguments("get_user_tasks", call.args)
            for call in function_calls
        ]
    except (AttributeError, KeyError, TypeError, ValueError):
        return [
            {
                "ok": False,
                "error": "Some task details are missing or invalid.",
            }
            for _ in function_calls
        ]

    statuses = [item.get("status") for item in arguments]
    if any(status != statuses[0] for status in statuses[1:]):
        return None

    priorities = [item.get("priority") for item in arguments]
    query = {}
    if statuses[0] is not None:
        query["status"] = statuses[0]
    if all(priority == priorities[0] for priority in priorities[1:]):
        if priorities[0] is not None:
            query["priority"] = priorities[0]

    result = dispatch_tool_call("get_user_tasks", query)
    if not result["ok"]:
        return [result for _ in function_calls]

    tasks = result["result"]
    responses = []
    for item in arguments:
        priority = item.get("priority")
        filtered_tasks = (
            tasks
            if priority is None
            else [task for task in tasks if task.get("priority") == priority]
        )
        responses.append({"ok": True, "result": filtered_tasks})
    return responses


def confirm_task_deletion(task_id):
    """Delete the task after the chat route has verified explicit confirmation."""
    try:
        _validate_task_id(task_id)
        result = task_service.delete_task(task_id)
    except (TypeError, ValueError):
        return {"ok": False, "message": "That task could not be deleted."}
    except TaskServiceError as error:
        return {"ok": False, "message": _task_service_error(error)}
    except Exception:
        logger.exception("Unexpected confirmed task deletion failure.")
        return {
            "ok": False,
            "message": "The task could not be deleted right now.",
        }

    if result is not True:
        return {"ok": False, "message": "That task could not be deleted."}
    return {"ok": True}
