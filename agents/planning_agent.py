import logging
from datetime import date, datetime, time

from google.genai import types

from services import event_service, reminder_service, task_service
from services.event_service import (
    AuthenticationRequiredError as EventAuthenticationRequiredError,
    EventDatabaseError,
    EventServiceError,
)
from services.reminder_service import (
    AuthenticationRequiredError as ReminderAuthenticationRequiredError,
    ReminderDatabaseError,
    ReminderServiceError,
)
from services.task_service import (
    AuthenticationRequiredError as TaskAuthenticationRequiredError,
    TaskDatabaseError,
    TaskServiceError,
)

logger = logging.getLogger(__name__)


def _object_schema(properties, required=()):
    return types.Schema(
        type="OBJECT",
        properties=properties,
        required=list(required),
    )


def _string_schema(description):
    return types.Schema(type="STRING", description=description)


PLANNING_FUNCTION_DECLARATIONS = [
    types.FunctionDeclaration(
        name="get_day_plan",
        description=(
            "Build a read-only daily plan from the signed-in user's pending "
            "and in-progress tasks, pending reminders, and scheduled events."
        ),
        parameters=_object_schema(
            {
                "plan_date": _string_schema(
                    "Optional local plan date in YYYY-MM-DD format."
                )
            }
        ),
    ),
]

_DECLARATIONS_BY_NAME = {
    declaration.name: declaration
    for declaration in PLANNING_FUNCTION_DECLARATIONS
}

_PRIORITY_RANK = {"High": 0, "Medium": 1, "Low": 2, None: 3}


def validate_planning_arguments(name, arguments):
    """Strictly validate a Planning tool and return normalized arguments."""
    if not isinstance(name, str) or name not in _DECLARATIONS_BY_NAME:
        raise ValueError
    if not isinstance(arguments, dict):
        raise ValueError

    allowed = set(
        _DECLARATIONS_BY_NAME[name].parameters.properties
    )
    if set(arguments) - allowed:
        raise ValueError

    args = dict(arguments)
    if "plan_date" in args:
        plan_date = args["plan_date"]
        if not isinstance(plan_date, str):
            raise ValueError
        try:
            parsed = date.fromisoformat(plan_date)
        except ValueError as error:
            raise ValueError from error
        if parsed.isoformat() != plan_date:
            raise ValueError
        args["plan_date"] = parsed
    else:
        args["plan_date"] = date.today()
    return args


def _json_compatible(value):
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, dict):
        return {key: _json_compatible(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_compatible(item) for item in value]
    return value


def _safe_service_error(error):
    if isinstance(
        error,
        (
            TaskAuthenticationRequiredError,
            ReminderAuthenticationRequiredError,
            EventAuthenticationRequiredError,
        ),
    ):
        return "Your session is no longer valid. Please sign in again."
    if isinstance(
        error,
        (TaskDatabaseError, ReminderDatabaseError, EventDatabaseError),
    ):
        return "Planning information is temporarily unavailable."
    if isinstance(
        error,
        (TaskServiceError, ReminderServiceError, EventServiceError),
    ):
        return "Planning information could not be loaded safely."
    return "The day plan could not be created safely."


def _as_date(value):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value[:10])
        except ValueError:
            return None
    return None


def _as_time(value):
    if isinstance(value, time):
        return value
    if isinstance(value, datetime):
        return value.time().replace(tzinfo=None)
    if isinstance(value, str):
        try:
            parsed = time.fromisoformat(value)
            return parsed if parsed.tzinfo is None else None
        except ValueError:
            return None
    return None


def _task_sort_key(task):
    due_date = _as_date(task.get("due_date"))
    due_time = _as_time(task.get("due_time"))
    in_progress = task.get("status") == "In Progress"
    priority = _PRIORITY_RANK.get(task.get("priority"), 3)
    return (
        0 if in_progress else 1,
        due_date is not None,
        due_date or date.max,
        due_time or time.max,
        priority,
        str(task.get("title") or ""),
    )


def _reminder_sort_key(reminder):
    reminder_at = reminder.get("reminder_at")
    if isinstance(reminder_at, datetime):
        parsed = reminder_at
    elif isinstance(reminder_at, str):
        try:
            parsed = datetime.fromisoformat(reminder_at)
            if parsed.tzinfo is not None:
                return (datetime.max, str(reminder.get("title") or ""))
        except ValueError:
            return (datetime.max, str(reminder.get("title") or ""))
    else:
        return (datetime.max, str(reminder.get("title") or ""))
    return (parsed, str(reminder.get("title") or ""))


def _event_sort_key(event):
    start_time = event.get("start_time")
    if isinstance(start_time, datetime):
        parsed = start_time
    elif isinstance(start_time, str):
        try:
            parsed = datetime.fromisoformat(start_time)
        except ValueError:
            return (datetime.max, str(event.get("title") or ""))
    else:
        return (datetime.max, str(event.get("title") or ""))
    if parsed.tzinfo is not None:
        return (datetime.max, str(event.get("title") or ""))
    return (parsed, str(event.get("title") or ""))


def _event_times(event):
    start_time = event.get("start_time")
    end_time = event.get("end_time")

    if isinstance(start_time, datetime):
        start = start_time
    elif isinstance(start_time, str):
        try:
            start = datetime.fromisoformat(start_time)
        except ValueError:
            return None, None
    else:
        return None, None

    if start.tzinfo is not None:
        return None, None

    if end_time is None:
        end = None
    elif isinstance(end_time, datetime):
        end = end_time
    elif isinstance(end_time, str):
        try:
            end = datetime.fromisoformat(end_time)
        except ValueError:
            return start, None
    else:
        end = None

    if end is not None and end.tzinfo is not None:
        return None, None
    return start, end


def _build_day_plan(plan_date):
    pending = task_service.get_user_tasks(status="Pending")
    in_progress = task_service.get_user_tasks(status="In Progress")
    all_reminders = reminder_service.get_user_reminders()
    all_events = event_service.get_user_events()

    tasks_by_id = {}
    for task in pending + in_progress:
        if isinstance(task, dict) and task.get("id") is not None:
            tasks_by_id[task["id"]] = task

    overdue_tasks = []
    due_today_tasks = []
    future_tasks = []
    flexible_tasks = []
    in_progress_tasks = []

    for task in tasks_by_id.values():
        due_date = _as_date(task.get("due_date"))
        status = task.get("status")
        if status == "In Progress":
            in_progress_tasks.append(task)
        if due_date is None:
            flexible_tasks.append(task)
        elif due_date < plan_date:
            overdue_tasks.append(task)
        elif due_date == plan_date:
            due_today_tasks.append(task)
        else:
            future_tasks.append(task)

    overdue_tasks.sort(key=_task_sort_key)
    due_today_tasks.sort(key=_task_sort_key)
    future_tasks.sort(key=_task_sort_key)
    flexible_tasks.sort(key=_task_sort_key)
    in_progress_tasks.sort(key=_task_sort_key)

    fixed_reminders = []
    upcoming_reminders = []
    seen_reminders = set()
    for reminder in all_reminders:
        if not isinstance(reminder, dict):
            continue
        if reminder.get("status") != "Pending":
            continue
        reminder_id = reminder.get("id")
        if reminder_id is not None:
            if reminder_id in seen_reminders:
                continue
            seen_reminders.add(reminder_id)

        reminder_at = reminder.get("reminder_at")
        reminder_date = _as_date(reminder_at)
        if reminder_date == plan_date:
            fixed_reminders.append(reminder)
        elif reminder_date is not None and reminder_date > plan_date:
            upcoming_reminders.append(reminder)

    fixed_reminders.sort(key=_reminder_sort_key)
    upcoming_reminders.sort(key=_reminder_sort_key)

    fixed_events = []
    upcoming_events = []
    seen_events = set()
    for event in all_events:
        if not isinstance(event, dict):
            continue
        event_id = event.get("id")
        if event_id is not None:
            if event_id in seen_events:
                continue
            seen_events.add(event_id)

        start_time, end_time = _event_times(event)
        if start_time is None:
            continue
        start_date = start_time.date()
        end_date = end_time.date() if end_time is not None else None

        if start_date <= plan_date:
            if end_time is None or end_date >= plan_date:
                fixed_events.append(event)
        elif start_date > plan_date:
            upcoming_events.append(event)

    fixed_events.sort(key=_event_sort_key)
    upcoming_events.sort(key=_event_sort_key)

    return {
        "ok": True,
        "plan_date": plan_date.isoformat(),
        "date": plan_date.isoformat(),
        "pending_tasks": overdue_tasks
        + due_today_tasks
        + future_tasks
        + flexible_tasks,
        "reminders": fixed_reminders + upcoming_reminders,
        "events": fixed_events + upcoming_events,
        "overdue_tasks": overdue_tasks,
        "due_today_tasks": due_today_tasks,
        "in_progress_tasks": in_progress_tasks,
        "flexible_tasks": flexible_tasks,
        "future_tasks": future_tasks,
        "fixed_reminders": fixed_reminders,
        "upcoming_reminders": upcoming_reminders,
        "fixed_events": fixed_events,
        "upcoming_events": upcoming_events,
        "task_duration_available": False,
        "calendar_availability_available": False,
        "result": {
            "summary": (
                "No database duration or calendar availability is stored; "
                "Events and Reminders are existing commitments, while "
                "suggested Task ordering is not a booked or reserved "
                "time schedule."
            ),
        },
    }


def dispatch_planning_tool_call(name, arguments):
    """Retrieve and organize read-only planning data."""
    try:
        args = validate_planning_arguments(name, arguments)
    except (KeyError, TypeError, ValueError):
        return {
            "ok": False,
            "error": "The plan date is invalid. Use YYYY-MM-DD format.",
        }

    try:
        plan = _build_day_plan(args["plan_date"])
    except (
        TaskServiceError,
        ReminderServiceError,
        EventServiceError,
    ) as error:
        return {"ok": False, "error": _safe_service_error(error)}
    except Exception:
        logger.exception("Unexpected planning tool failure for %s.", name)
        return {
            "ok": False,
            "error": "The day plan could not be created safely.",
        }

    return _json_compatible(plan)
