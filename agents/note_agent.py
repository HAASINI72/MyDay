import logging
from datetime import date, datetime, time

from google.genai import types

from services import note_service
from services.note_service import (
    AuthenticationRequiredError,
    NoteDatabaseError,
    NoteNotFoundError,
    NoteServiceError,
    NoteValidationError,
)

logger = logging.getLogger(__name__)


class NoteDeletionConfirmationRequired(Exception):
    """Signals that the user must confirm a pending note deletion."""

    def __init__(self, note_id, title):
        self.note_id = note_id
        self.title = title
        super().__init__("Note deletion requires explicit confirmation.")


def _object_schema(properties, required=()):
    return types.Schema(
        type="OBJECT",
        properties=properties,
        required=list(required),
    )


def _string_schema(description):
    return types.Schema(type="STRING", description=description)


_NOTE_ID_SCHEMA = types.Schema(
    type="INTEGER",
    description="The ID of a note belonging to the signed-in user.",
)

NOTE_FUNCTION_DECLARATIONS = [
    types.FunctionDeclaration(
        name="create_note",
        description="Create a note for the signed-in user.",
        parameters=_object_schema(
            {
                "title": _string_schema("Required note title."),
                "content": _string_schema(
                    "Optional note content. It may be an empty string."
                ),
            },
            required=("title",),
        ),
    ),
    types.FunctionDeclaration(
        name="get_user_notes",
        description="List all notes belonging to the signed-in user.",
        parameters=_object_schema({}),
    ),
    types.FunctionDeclaration(
        name="search_notes",
        description=(
            "Search the signed-in user's notes by title and content."
        ),
        parameters=_object_schema(
            {
                "query": _string_schema(
                    "A non-empty phrase to search for in note titles and content."
                )
            },
            required=("query",),
        ),
    ),
    types.FunctionDeclaration(
        name="get_note_by_id",
        description="Retrieve one note belonging to the signed-in user.",
        parameters=_object_schema(
            {"note_id": _NOTE_ID_SCHEMA},
            required=("note_id",),
        ),
    ),
    types.FunctionDeclaration(
        name="update_note",
        description=(
            "Update the title and/or content of one of the signed-in user's "
            "notes. At least one field besides note_id is required."
        ),
        parameters=_object_schema(
            {
                "note_id": _NOTE_ID_SCHEMA,
                "title": _string_schema("New note title."),
                "content": _string_schema(
                    "New note content. An empty string clears the content."
                ),
            },
            required=("note_id",),
        ),
    ),
    types.FunctionDeclaration(
        name="delete_note",
        description=(
            "Request deletion of a note belonging to the signed-in user. "
            "Deletion is not performed until the user explicitly confirms."
        ),
        parameters=_object_schema(
            {"note_id": _NOTE_ID_SCHEMA},
            required=("note_id",),
        ),
    ),
]

_DECLARATIONS_BY_NAME = {
    declaration.name: declaration
    for declaration in NOTE_FUNCTION_DECLARATIONS
}


def _validate_note_id(value):
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        raise ValueError


def _validate_title(value):
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > 255:
        raise ValueError


def _validate_content(value):
    if not isinstance(value, str):
        raise ValueError


def validate_note_arguments(name, arguments):
    """Validate a declared Note tool and return its normalized arguments."""
    if not isinstance(name, str) or name not in _DECLARATIONS_BY_NAME:
        raise ValueError
    if not isinstance(arguments, dict):
        raise ValueError

    schema = _DECLARATIONS_BY_NAME[name].parameters
    allowed = set(schema.properties)
    required = set(schema.required or [])
    if set(arguments) - allowed or required - set(arguments):
        raise ValueError

    args = dict(arguments)
    if name == "create_note":
        _validate_title(args["title"])
        if "content" in args:
            _validate_content(args["content"])
        args.setdefault("content", "")
    elif name == "search_notes":
        query = args["query"]
        if not isinstance(query, str) or not query.strip():
            raise ValueError
        args["query"] = query.strip()
    elif name in {"get_note_by_id", "delete_note"}:
        _validate_note_id(args["note_id"])
    elif name == "update_note":
        _validate_note_id(args["note_id"])
        fields = set(args) - {"note_id"}
        if not fields:
            raise ValueError
        if "title" in args:
            _validate_title(args["title"])
        if "content" in args:
            _validate_content(args["content"])

    return args


def _json_compatible(value):
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, dict):
        return {key: _json_compatible(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_compatible(item) for item in value]
    return value


def _note_service_error(error):
    if isinstance(error, NoteNotFoundError):
        return "That note could not be found or is unavailable."
    if isinstance(error, NoteValidationError):
        return "One or more note details are invalid."
    if isinstance(error, AuthenticationRequiredError):
        return "Your session is no longer valid. Please sign in again."
    if isinstance(error, NoteDatabaseError):
        return "Note storage is temporarily unavailable."
    return "The note operation could not be completed."


def dispatch_note_tool_call(name, arguments):
    """Validate and dispatch an allow-listed tool using only note_service."""
    if not isinstance(name, str) or name not in _DECLARATIONS_BY_NAME:
        return {"ok": False, "error": "That note action is not available."}

    try:
        args = validate_note_arguments(name, arguments)
    except (KeyError, TypeError, ValueError):
        return {
            "ok": False,
            "error": "Some note details are missing or invalid.",
        }

    try:
        if name == "create_note":
            result = note_service.create_note(**args)
        elif name == "get_user_notes":
            result = note_service.get_user_notes()
        elif name == "search_notes":
            result = note_service.search_notes(**args)
        elif name == "get_note_by_id":
            result = note_service.get_note_by_id(**args)
        elif name == "update_note":
            result = note_service.update_note(**args)
        else:
            note = note_service.get_note_by_id(args["note_id"])
            title = note.get("title")
            if not isinstance(title, str) or not title:
                title = "this note"
            raise NoteDeletionConfirmationRequired(args["note_id"], title)
    except NoteDeletionConfirmationRequired:
        raise
    except NoteServiceError as error:
        return {"ok": False, "error": _note_service_error(error)}
    except Exception:
        logger.exception("Unexpected note tool failure for %s.", name)
        return {
            "ok": False,
            "error": "The note operation could not be completed.",
        }

    if name == "create_note" and (
        not isinstance(result, int) or isinstance(result, bool) or result < 1
    ):
        return {"ok": False, "error": "The note could not be created."}
    if name == "get_user_notes" or name == "search_notes":
        if not isinstance(result, list):
            return {"ok": False, "error": "Notes could not be loaded."}
    if name == "get_note_by_id" and not isinstance(result, dict):
        return {"ok": False, "error": "The note could not be loaded."}
    if name == "update_note" and result is not True:
        return {"ok": False, "error": "The note could not be updated."}

    return {"ok": True, "result": _json_compatible(result)}


def confirm_note_deletion(note_id):
    """Delete a note after chat verifies explicit confirmation."""
    try:
        _validate_note_id(note_id)
        result = note_service.delete_note(note_id)
    except (TypeError, ValueError):
        return {"ok": False, "message": "That note could not be deleted."}
    except NoteServiceError as error:
        return {"ok": False, "message": _note_service_error(error)}
    except Exception:
        logger.exception("Unexpected confirmed note deletion failure.")
        return {
            "ok": False,
            "message": "The note could not be deleted right now.",
        }

    if result is not True:
        return {"ok": False, "message": "That note could not be deleted."}
    return {"ok": True}
