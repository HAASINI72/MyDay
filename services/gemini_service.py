import os
from functools import lru_cache

import httpx2
from dotenv import load_dotenv
from google import genai
from google.auth.exceptions import TransportError
from google.genai import errors, types

from agents.task_agent import (
    TASK_FUNCTION_DECLARATIONS,
    TaskDeletionConfirmationRequired,
    TaskToolExecutionError,
    dispatch_tool_call,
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
    "authoritative; only report a task operation as successful when its tool "
    "result explicitly confirms success. A deletion request is not complete "
    "until the user explicitly confirms it."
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
            types.Tool(function_declarations=TASK_FUNCTION_DECLARATIONS)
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
        if len(function_calls) != 1:
            raise TaskToolExecutionError(
                "I can handle one task action at a time. Please try them separately."
            )

        try:
            model_content = response.candidates[0].content
        except (AttributeError, IndexError, TypeError) as error:
            raise GeminiResponseError from error
        if model_content is None:
            raise GeminiResponseError
        contents.append(model_content)

        function_call = function_calls[0]
        result = dispatch_tool_call(
            function_call.name,
            function_call.args,
        )
        if not result["ok"]:
            raise TaskToolExecutionError(result["error"])

        function_response = types.Part.from_function_response(
            name=function_call.name,
            response=result,
            id=function_call.id,
        )
        contents.append(
            types.Content(role="user", parts=[function_response])
        )

    raise GeminiResponseError
