import os
from functools import lru_cache

import httpx2
from dotenv import load_dotenv
from google import genai
from google.auth.exceptions import TransportError
from google.genai import errors, types

from agents.event_agent import (
    EVENT_FUNCTION_DECLARATIONS,
    dispatch_event_tool_call,
    validate_event_arguments,
)
from agents.planning_agent import (
    PLANNING_FUNCTION_DECLARATIONS,
    dispatch_planning_tool_call,
    validate_planning_arguments,
)
from agents.reminder_agent import (
    REMINDER_FUNCTION_DECLARATIONS,
    dispatch_reminder_tool_call,
    validate_reminder_arguments,
)
from agents.note_agent import (
    NOTE_FUNCTION_DECLARATIONS,
    dispatch_note_tool_call,
    validate_note_arguments,
)
from agents.task_agent import (
    TASK_FUNCTION_DECLARATIONS,
    TaskDeletionConfirmationRequired,
    TaskToolExecutionError,
    _validate_arguments as _validate_task_arguments,
    dispatch_tool_call,
    dispatch_task_listing_calls,
)

load_dotenv()

SYSTEM_INSTRUCTION = (
    "You are MyDay AI, an intelligent personal productivity assistant. "
    "Your purpose is to help users organize their daily lives, manage tasks, "
    "plan schedules, maintain notes and remember important activities. "
    "Be friendly, clear, practical and concise. Understand natural-language "
    "requests. Do not claim to have created tasks, notes or reminders unless "
    "a backend tool has actually completed that action. For now, answer "
    "general questions and help users plan their day. Treat tool results as "
    "authoritative; only report task or note operations as successful when "
    "their tool result explicitly confirms success. A deletion request is not "
    "complete until the user explicitly confirms it."
)


class GeminiServiceError(Exception):
    """Base error for safe handling of Gemini service failures."""


class GeminiConfigurationError(GeminiServiceError):
    """Raised when required Gemini settings are missing."""


class GeminiRequestError(GeminiServiceError):
    """Raised when the Gemini request fails."""


class GeminiResponseError(GeminiServiceError):
    """Raised when Gemini returns no usable text."""


MAX_TOOL_CALLING_ROUNDS = 5
_TASK_TOOL_NAMES = {
    declaration.name for declaration in TASK_FUNCTION_DECLARATIONS
}
_NOTE_TOOL_NAMES = {
    declaration.name for declaration in NOTE_FUNCTION_DECLARATIONS
}
_REMINDER_TOOL_NAMES = {
    declaration.name for declaration in REMINDER_FUNCTION_DECLARATIONS
}
_PLANNING_TOOL_NAMES = {
    declaration.name for declaration in PLANNING_FUNCTION_DECLARATIONS
}
_EVENT_TOOL_NAMES = {
    declaration.name for declaration in EVENT_FUNCTION_DECLARATIONS
}
_MUTATING_TOOL_NAMES = {
    "create_task",
    "update_task",
    "complete_task",
    "delete_task",
    "create_note",
    "update_note",
    "delete_note",
    "create_reminder",
    "update_reminder",
    "complete_reminder",
    "delete_reminder",
    "create_event",
    "update_event",
    "delete_event",
}


def _validate_function_calls(function_calls):
    """Preflight every tool call before a multi-call batch can execute."""
    for function_call in function_calls:
        name = getattr(function_call, "name", None)
        arguments = getattr(function_call, "args", None)
        if not isinstance(name, str):
            raise TaskToolExecutionError(
                "Some task or note details are missing or invalid."
            )
        try:
            if name in _TASK_TOOL_NAMES:
                _validate_task_arguments(name, arguments)
            elif name in _NOTE_TOOL_NAMES:
                validate_note_arguments(name, arguments)
            elif name in _REMINDER_TOOL_NAMES:
                validate_reminder_arguments(name, arguments)
            elif name in _PLANNING_TOOL_NAMES:
                validate_planning_arguments(name, arguments)
            elif name in _EVENT_TOOL_NAMES:
                validate_event_arguments(name, arguments)
            else:
                raise TaskToolExecutionError(
                    "That task, note, reminder, planning or event action is not available."
                )
        except (KeyError, TypeError, ValueError):
            raise TaskToolExecutionError(
                "Some task or note details are missing or invalid."
            ) from None


def _dispatch_function_call(function_call):
    if function_call.name in _TASK_TOOL_NAMES:
        return dispatch_tool_call(function_call.name, function_call.args)
    if function_call.name in _NOTE_TOOL_NAMES:
        return dispatch_note_tool_call(function_call.name, function_call.args)
    if function_call.name in _REMINDER_TOOL_NAMES:
        return dispatch_reminder_tool_call(function_call.name, function_call.args)
    if function_call.name in _PLANNING_TOOL_NAMES:
        return dispatch_planning_tool_call(function_call.name, function_call.args)
    if function_call.name in _EVENT_TOOL_NAMES:
        return dispatch_event_tool_call(function_call.name, function_call.args)
    raise TaskToolExecutionError("That tool action is not available.")


@lru_cache(maxsize=1)
def _get_client(api_key):
    return genai.Client(api_key=api_key)


def generate_reply(history):
    api_key = os.getenv("GEMINI_API_KEY")
    model = os.getenv("GEMINI_MODEL")
    if not api_key or not model:
        raise GeminiConfigurationError

    contents = [
        types.Content(
            role="model" if item["role"] == "assistant" else "user",
            parts=[types.Part.from_text(text=item["message"])],
        )
        for item in history
    ]

    client = _get_client(api_key)
    config = types.GenerateContentConfig(
        system_instruction=SYSTEM_INSTRUCTION,
        tools=[
            types.Tool(
                function_declarations=[
                    *TASK_FUNCTION_DECLARATIONS,
                    *NOTE_FUNCTION_DECLARATIONS,
                    *REMINDER_FUNCTION_DECLARATIONS,
                    *PLANNING_FUNCTION_DECLARATIONS,
                    *EVENT_FUNCTION_DECLARATIONS,
                ]
            )
        ],
        tool_config=types.ToolConfig(
            function_calling_config=types.FunctionCallingConfig(
                mode="AUTO",
            )
        ),
        automatic_function_calling=types.AutomaticFunctionCallingConfig(
            disable=True
        ),
    )

    for tool_round in range(MAX_TOOL_CALLING_ROUNDS + 1):
        try:
            response = client.models.generate_content(
                model=model,
                contents=contents,
                config=config,
            )
        except (
            errors.APIError,
            httpx2.TransportError,
            TransportError,
            OSError,
            TimeoutError,
        ) as error:
            raise GeminiRequestError(type(error).__name__) from error

        try:
            function_calls = response.function_calls
        except (AttributeError, ValueError) as error:
            raise GeminiResponseError from error

        if not function_calls:
            try:
                reply = response.text
            except (AttributeError, ValueError) as error:
                raise GeminiResponseError from error

            if not isinstance(reply, str) or not reply.strip():
                raise GeminiResponseError
            return reply.strip()

        if tool_round >= MAX_TOOL_CALLING_ROUNDS:
            raise GeminiResponseError
        _validate_function_calls(function_calls)

        batch_results = None
        if len(function_calls) > 1:
            if any(
                function_call.name in _MUTATING_TOOL_NAMES
                for function_call in function_calls
            ):
                raise TaskToolExecutionError(
                    "I can safely perform one change at a time. "
                    "Please request each change separately."
                )
            if all(
                function_call.name == "get_user_tasks"
                for function_call in function_calls
            ):
                batch_results = dispatch_task_listing_calls(function_calls)
                if batch_results is None:
                    raise TaskToolExecutionError(
                        "I can safely handle task-list requests only when "
                        "their status filters are compatible."
                    )

        try:
            model_content = response.candidates[0].content
        except (AttributeError, IndexError, TypeError) as error:
            raise GeminiResponseError from error
        if model_content is None:
            raise GeminiResponseError
        contents.append(model_content)

        if batch_results is None:
            batch_results = [
                _dispatch_function_call(function_call)
                for function_call in function_calls
            ]
        for result in batch_results:
            if not result["ok"]:
                raise TaskToolExecutionError(result["error"])

        function_responses = [
            types.Part(
                function_response=types.FunctionResponse(
                    name=call.name,
                    response=result,
                    id=call.id,
                )
            )
            for call, result in zip(function_calls, batch_results)
        ]
        contents.append(
            types.Content(role="user", parts=function_responses)
        )

    raise GeminiResponseError
