from datetime import datetime

from flask import Blueprint, jsonify, request, session

from services.note_service import (
    AuthenticationRequiredError,
    NoteDatabaseError,
    NoteNotFoundError,
    NoteServiceError,
    NoteValidationError,
    create_note,
    delete_note,
    get_note_by_id,
    get_user_notes,
    search_notes,
    update_note,
)

notes_bp = Blueprint("notes", __name__)


def _is_authenticated():
    if not session.get("user_id"):
        return False
    return True


def _json_body():
    if not request.is_json:
        return None, (jsonify(error="A JSON request is required."), 415)

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return None, (jsonify(error="A JSON object is required."), 400)
    return data, None


def _serialize_note(note):
    serialized = dict(note)
    for key, value in serialized.items():
        if isinstance(value, datetime):
            serialized[key] = value.isoformat()
    return serialized


def _serialize_notes(notes):
    return [_serialize_note(note) for note in notes]


def _service_error_response(error):
    if isinstance(error, AuthenticationRequiredError):
        return jsonify(error="Authentication is required."), 401
    if isinstance(error, NoteValidationError):
        return jsonify(error=str(error)), 400
    if isinstance(error, NoteNotFoundError):
        return jsonify(error="Note not found."), 404
    if isinstance(error, NoteDatabaseError):
        return jsonify(error="Notes are temporarily unavailable."), 503
    if isinstance(error, NoteServiceError):
        return jsonify(error="The note operation could not be completed."), 503
    raise TypeError("Expected a Notes Service error.")


@notes_bp.get("/api/notes")
def list_notes():
    if not _is_authenticated():
        return jsonify(error="Authentication is required."), 401

    search_query = request.args.get("search", "").strip()
    try:
        if search_query:
            notes = search_notes(search_query)
        else:
            notes = get_user_notes()
        return jsonify(notes=_serialize_notes(notes))
    except NoteServiceError as error:
        return _service_error_response(error)


@notes_bp.post("/api/notes")
def create():
    if not _is_authenticated():
        return jsonify(error="Authentication is required."), 401

    data, error_response = _json_body()
    if error_response:
        return error_response
    if set(data) - {"title", "content"}:
        return jsonify(error="Only title and content are accepted."), 400

    try:
        note_id = create_note(data.get("title"), data.get("content", ""))
        note = get_note_by_id(note_id)
        return jsonify(note=_serialize_note(note)), 201
    except NoteServiceError as error:
        return _service_error_response(error)


@notes_bp.get("/api/notes/<int:note_id>")
def get_note(note_id):
    if not _is_authenticated():
        return jsonify(error="Authentication is required."), 401

    try:
        note = get_note_by_id(note_id)
        return jsonify(note=_serialize_note(note))
    except NoteServiceError as error:
        return _service_error_response(error)


@notes_bp.patch("/api/notes/<int:note_id>")
def patch_note(note_id):
    if not _is_authenticated():
        return jsonify(error="Authentication is required."), 401

    data, error_response = _json_body()
    if error_response:
        return error_response
    if set(data) - {"title", "content"}:
        return jsonify(error="Only title and content can be updated."), 400
    if not data:
        return jsonify(error="At least one note field must be provided."), 400
    if any(not isinstance(value, str) for value in data.values()):
        return jsonify(error="Title and content must be text."), 400

    try:
        update_note(note_id, **data)
        note = get_note_by_id(note_id)
        return jsonify(note=_serialize_note(note))
    except NoteServiceError as error:
        return _service_error_response(error)


@notes_bp.delete("/api/notes/<int:note_id>")
def remove_note(note_id):
    if not _is_authenticated():
        return jsonify(error="Authentication is required."), 401

    data, error_response = _json_body()
    if error_response:
        return error_response
    if data.get("confirm") is not True:
        return jsonify(error="Explicit confirmation is required to delete a note."), 400

    try:
        delete_note(note_id)
        return jsonify(deleted=True, message="Note deleted successfully.")
    except NoteServiceError as error:
        return _service_error_response(error)
