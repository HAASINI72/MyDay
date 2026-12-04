const chatForm = document.querySelector("#chat-form");
const chatInput = document.querySelector("#chat-input");
const chatMessages = document.querySelector("#chat-messages");
const chatHistory = document.querySelector("#chat-history");
const chatLive = document.querySelector("#chat-live");
const sendButton = chatForm.querySelector(".send-button");
const appShell = document.querySelector(".app-shell");
const menuToggle = document.querySelector(".menu-toggle");
const sidebarScrim = document.querySelector(".sidebar-scrim");
const assistantSection = document.querySelector("#assistant");
const notesSection = document.querySelector("#notes");
const remindersSection = document.querySelector("#reminders");
const eventsSection = document.querySelector("#events");
const pageTitle = document.querySelector("#page-title");
const workspaceLinks = document.querySelectorAll(".primary-nav a[data-view]");
const notesSearch = document.querySelector("#notes-search");
const createNoteButton = document.querySelector("#create-note-button");
const notesList = document.querySelector("#notes-list");
const notesListEmpty = document.querySelector("#notes-list-empty");
const notesListStatus = document.querySelector("#notes-list-status");
const noteEditorEmpty = document.querySelector("#note-editor-empty");
const noteEditorForm = document.querySelector("#note-editor-form");
const noteEditorState = document.querySelector("#note-editor-state");
const noteEditorStatus = document.querySelector("#note-editor-status");
const noteTitle = document.querySelector("#note-title");
const noteContent = document.querySelector("#note-content");
const saveNoteButton = document.querySelector("#save-note-button");
const deleteNoteButton = document.querySelector("#delete-note-button");
const remindersSearch = document.querySelector("#reminders-search");
const createReminderButton = document.querySelector("#create-reminder-button");
const remindersList = document.querySelector("#reminders-list");
const remindersListEmpty = document.querySelector("#reminders-list-empty");
const remindersListStatus = document.querySelector("#reminders-list-status");
const pendingReminderCount = document.querySelector("#pending-reminder-count");
const completedReminderCount = document.querySelector("#completed-reminder-count");
const reminderEditorEmpty = document.querySelector("#reminder-editor-empty");
const reminderEditorForm = document.querySelector("#reminder-editor-form");
const reminderEditorState = document.querySelector("#reminder-editor-state");
const reminderEditorStatus = document.querySelector("#reminder-editor-status");
const reminderTitle = document.querySelector("#reminder-title");
const reminderDescription = document.querySelector("#reminder-description");
const reminderDate = document.querySelector("#reminder-date");
const reminderTime = document.querySelector("#reminder-time");
const saveReminderButton = document.querySelector("#save-reminder-button");
const completeReminderButton = document.querySelector("#complete-reminder-button");
const deleteReminderButton = document.querySelector("#delete-reminder-button");
const eventsSearch = document.querySelector("#events-search");
const createEventButton = document.querySelector("#create-event-button");
const eventsList = document.querySelector("#events-list");
const eventsListEmpty = document.querySelector("#events-list-empty");
const eventsListStatus = document.querySelector("#events-list-status");
const eventEditorEmpty = document.querySelector("#event-editor-empty");
const eventEditorForm = document.querySelector("#event-editor-form");
const eventEditorState = document.querySelector("#event-editor-state");
const eventEditorStatus = document.querySelector("#event-editor-status");
const eventTitle = document.querySelector("#event-title");
const eventDescription = document.querySelector("#event-description");
const eventStartTime = document.querySelector("#event-start-time");
const eventEndTime = document.querySelector("#event-end-time");
const saveEventButton = document.querySelector("#save-event-button");
const deleteEventButton = document.querySelector("#delete-event-button");

let isSending = false;
let activeView = "assistant";
let notes = [];
let selectedNoteId = null;
let noteEditorMode = "empty";
let noteEditorReady = false;
let noteEditorDirty = false;
let notesLoaded = false;
let notesRequestSequence = 0;
let notesSearchTimer = null;
let isSavingNote = false;
let isDeletingNote = false;
let reminders = [];
let selectedReminderId = null;
let reminderEditorMode = "empty";
let reminderEditorReady = false;
let reminderEditorDirty = false;
let remindersLoaded = false;
let remindersRequestSequence = 0;
let remindersSearchTimer = null;
let isSavingReminder = false;
let isCompletingReminder = false;
let isDeletingReminder = false;
let events = [];
let selectedEventId = null;
let eventEditorMode = "empty";
let eventEditorReady = false;
let eventEditorDirty = false;
let eventsLoaded = false;
let eventsRequestSequence = 0;
let eventsSearchTimer = null;
let isSavingEvent = false;
let isDeletingEvent = false;

function scrollChatToBottom() {
    chatMessages.scrollTop = chatMessages.scrollHeight;
}

function addMessage(role, text, container = chatLive) {
    const isUser = role === "user";
    const message = document.createElement("article");
    message.className = `chat-message ${isUser ? "user-message" : "assistant-message"}`;

    const avatar = document.createElement("span");
    avatar.className = `message-avatar ${isUser ? "user-avatar" : "assistant-avatar"}`;
    avatar.setAttribute("aria-hidden", "true");
    avatar.textContent = isUser ? "Y" : "✦";

    const body = document.createElement("div");
    body.className = "message-body";

    const meta = document.createElement("div");
    meta.className = "message-meta";

    const name = document.createElement("span");
    name.textContent = isUser ? "You" : "MyDay AI";

    const time = document.createElement("time");
    time.textContent = "Just now";

    const bubble = document.createElement("div");
    bubble.className = "message-bubble";

    const content = document.createElement("p");
    content.textContent = text;

    meta.append(name, time);
    bubble.append(content);
    body.append(meta, bubble);
    message.append(avatar, body);
    container.append(message);
    scrollChatToBottom();
    return message;
}

function addTypingIndicator() {
    const message = document.createElement("article");
    message.className = "chat-message assistant-message typing-message";
    message.setAttribute("role", "status");
    message.setAttribute("aria-label", "MyDay AI is responding");

    const avatar = document.createElement("span");
    avatar.className = "message-avatar assistant-avatar";
    avatar.setAttribute("aria-hidden", "true");
    avatar.textContent = "✦";

    const body = document.createElement("div");
    body.className = "message-body";
    const meta = document.createElement("div");
    meta.className = "message-meta";
    const name = document.createElement("span");
    name.textContent = "MyDay AI";
    const time = document.createElement("time");
    time.textContent = "Thinking";
    meta.append(name, time);

    const bubble = document.createElement("div");
    bubble.className = "message-bubble";
    const dots = document.createElement("span");
    dots.className = "typing-indicator";
    dots.setAttribute("aria-hidden", "true");
    for (let index = 0; index < 3; index += 1) {
        dots.append(document.createElement("span"));
    }

    bubble.append(dots);
    body.append(meta, bubble);
    message.append(avatar, body);
    chatLive.append(message);
    scrollChatToBottom();
    return message;
}

async function loadConversationHistory() {
    try {
        const response = await fetch("/api/chat", {
            headers: { Accept: "application/json" },
        });
        const data = await response.json();
        if (!response.ok || !data || !Array.isArray(data.messages)) {
            throw new Error("Conversation history is unavailable.");
        }

        data.messages.forEach((item) => {
            if (
                item &&
                (item.role === "user" || item.role === "assistant") &&
                typeof item.message === "string"
            ) {
                addMessage(item.role, item.message, chatHistory);
            }
        });
    } catch {
        addMessage(
            "assistant",
            "I couldn't load your recent conversation. You can still send a message.",
            chatHistory
        );
    }
}

chatForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const message = chatInput.value.trim();
    if (!message || isSending) {
        if (!message) {
            chatInput.focus();
        }
        return;
    }

    addMessage("user", message);
    chatInput.value = "";
    chatInput.style.height = "";
    isSending = true;
    sendButton.disabled = true;
    const typingMessage = addTypingIndicator();

    try {
        const response = await fetch("/api/chat", {
            method: "POST",
            headers: {
                Accept: "application/json",
                "Content-Type": "application/json",
            },
            body: JSON.stringify({ message }),
        });
        const data = await response.json();

        if (!response.ok) {
            const errorMessage =
                data && typeof data.error === "string"
                    ? data.error
                    : "I couldn't get a response just now. Please try again.";
            addMessage("assistant", errorMessage);
        } else if (data && typeof data.response === "string" && data.response.trim()) {
            addMessage("assistant", data.response);
        } else {
            addMessage(
                "assistant",
                "I couldn't understand the response. Please try sending your message again."
            );
        }
    } catch {
        addMessage(
            "assistant",
            "I couldn't reach MyDay AI just now. Please check your connection and try again."
        );
    } finally {
        typingMessage.remove();
        isSending = false;
        sendButton.disabled = false;
        chatInput.focus();
    }
});

chatInput.addEventListener("input", () => {
    chatInput.style.height = "auto";
    chatInput.style.height = `${Math.min(chatInput.scrollHeight, 144)}px`;
});

chatInput.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
        event.preventDefault();
        chatForm.requestSubmit();
    }
});

function setFeedback(element, message = "", state = "") {
    element.textContent = message;
    element.hidden = !message;
    if (state) {
        element.dataset.state = state;
    } else {
        delete element.dataset.state;
    }
}

function updateNoteControls() {
    const editorBusy = isSavingNote || isDeletingNote;
    const editorUnavailable = noteEditorMode === "existing" && !noteEditorReady;
    const controlsDisabled = editorBusy || editorUnavailable;

    notesSearch.disabled = editorBusy;
    createNoteButton.disabled = editorBusy;
    noteTitle.disabled = controlsDisabled;
    noteContent.disabled = controlsDisabled;
    saveNoteButton.disabled = editorBusy || editorUnavailable;
    deleteNoteButton.disabled =
        editorBusy || editorUnavailable || noteEditorMode !== "existing";

    notesList.querySelectorAll(".note-list-item").forEach((item) => {
        item.disabled = editorBusy;
    });
}

function updateEditor(note, mode) {
    selectedNoteId = mode === "existing" ? note.id : null;
    noteEditorMode = mode;
    noteEditorReady = true;
    noteEditorDirty = false;
    noteEditorEmpty.hidden = true;
    noteEditorForm.hidden = false;
    noteEditorState.textContent = mode === "new" ? "New note" : "Editing note";
    noteTitle.value = note ? note.title : "";
    noteContent.value = note ? note.content || "" : "";
    deleteNoteButton.hidden = mode !== "existing";
    setFeedback(noteEditorStatus);
    renderNotesList();
    updateNoteControls();
}

function clearEditor() {
    selectedNoteId = null;
    noteEditorMode = "empty";
    noteEditorReady = false;
    noteEditorDirty = false;
    noteEditorForm.hidden = true;
    noteEditorEmpty.hidden = false;
    noteTitle.value = "";
    noteContent.value = "";
    setFeedback(noteEditorStatus);
    renderNotesList();
    updateNoteControls();
}

function confirmDiscardChanges() {
    return !noteEditorDirty || window.confirm("Discard your unsaved note changes?");
}

function clearNotesSearchTimer() {
    window.clearTimeout(notesSearchTimer);
    notesSearchTimer = null;
}

function renderNotesList() {
    notesList.replaceChildren();
    const hasNotes = notes.length > 0;
    notesList.hidden = !hasNotes;
    notesListEmpty.hidden = hasNotes;

    const emptyHeading = notesListEmpty.querySelector("h2");
    const emptyMessage = notesListEmpty.querySelector("p");
    if (notesSearch.value.trim()) {
        emptyHeading.textContent = "No matching notes";
        emptyMessage.textContent = "Try another search or create a new note.";
    } else {
        emptyHeading.textContent = "No notes yet";
        emptyMessage.textContent = "Create a note to capture an idea, plan, or reminder.";
    }

    notes.forEach((note) => {
        const item = document.createElement("button");
        item.type = "button";
        item.className = "note-list-item";
        item.setAttribute("role", "listitem");
        item.setAttribute("aria-pressed", String(note.id === selectedNoteId));
        item.disabled = isSavingNote || isDeletingNote;
        if (note.id === selectedNoteId) {
            item.classList.add("is-selected");
        }

        const title = document.createElement("span");
        title.className = "note-list-title";
        title.textContent = typeof note.title === "string" ? note.title : "Untitled note";

        const preview = document.createElement("span");
        preview.className = "note-list-preview";
        const content = typeof note.content === "string" ? note.content.trim() : "";
        preview.textContent = content
            ? content.replace(/\s+/g, " ").slice(0, 140)
            : "No content yet.";

        item.append(title, preview);
        item.addEventListener("click", () => selectNote(note.id));
        notesList.append(item);
    });
}

async function requestNotesApi(url, options = {}) {
    const headers = {
        Accept: "application/json",
        ...(options.body ? { "Content-Type": "application/json" } : {}),
        ...(options.headers || {}),
    };
    const response = await fetch(url, { ...options, headers });
    let data = null;
    try {
        data = await response.json();
    } catch {
        data = null;
    }

    if (!response.ok) {
        throw new Error(
            data && typeof data.error === "string"
                ? data.error
                : "The note request could not be completed."
        );
    }
    if (!data || typeof data !== "object") {
        throw new Error("The server returned an invalid note response.");
    }
    return data;
}

async function loadNotes(query = notesSearch.value.trim()) {
    const requestSequence = ++notesRequestSequence;
    const searchQuery = query.trim();
    const url = searchQuery
        ? `/api/notes?search=${encodeURIComponent(searchQuery)}`
        : "/api/notes";

    notesList.setAttribute("aria-busy", "true");
    setFeedback(notesListStatus, searchQuery ? "Searching notes..." : "Loading notes...");
    try {
        const data = await requestNotesApi(url);
        if (requestSequence !== notesRequestSequence) {
            return;
        }
        if (!Array.isArray(data.notes)) {
            throw new Error("The server returned an invalid notes list.");
        }

        notes = data.notes;
        notesLoaded = true;
        renderNotesList();
        setFeedback(notesListStatus);
    } catch (error) {
        if (requestSequence === notesRequestSequence) {
            setFeedback(
                notesListStatus,
                error instanceof Error ? error.message : "Notes could not be loaded.",
                "error"
            );
        }
    } finally {
        if (requestSequence === notesRequestSequence) {
            notesList.setAttribute("aria-busy", "false");
        }
    }
}

async function selectNote(noteId) {
    if (isSavingNote || isDeletingNote || !confirmDiscardChanges()) {
        return;
    }
    if (
        noteEditorMode === "existing" &&
        selectedNoteId === noteId &&
        noteEditorReady
    ) {
        return;
    }

    selectedNoteId = noteId;
    noteEditorMode = "existing";
    noteEditorReady = false;
    noteEditorDirty = false;
    noteEditorEmpty.hidden = true;
    noteEditorForm.hidden = false;
    noteEditorState.textContent = "Loading note...";
    noteTitle.value = "";
    noteContent.value = "";
    setFeedback(noteEditorStatus, "Loading note...");
    renderNotesList();
    updateNoteControls();

    try {
        const data = await requestNotesApi(`/api/notes/${encodeURIComponent(noteId)}`);
        if (selectedNoteId !== noteId || noteEditorMode !== "existing") {
            return;
        }
        if (!data.note || data.note.id !== noteId) {
            throw new Error("The selected note could not be loaded.");
        }
        updateEditor(data.note, "existing");
    } catch (error) {
        if (selectedNoteId === noteId && noteEditorMode === "existing") {
            noteEditorReady = false;
            noteEditorState.textContent = "Unable to load note";
            setFeedback(
                noteEditorStatus,
                error instanceof Error ? error.message : "The selected note could not be loaded.",
                "error"
            );
            updateNoteControls();
        }
    }
}

function startNewNote() {
    if (isSavingNote || isDeletingNote || !confirmDiscardChanges()) {
        return;
    }
    if (notesSearch.value) {
        clearNotesSearchTimer();
        notesSearch.value = "";
        if (notesLoaded) {
            loadNotes("");
        }
    }
    updateEditor(null, "new");
    noteTitle.focus();
}

async function saveNote(event) {
    event.preventDefault();
    if (isSavingNote || isDeletingNote || !noteEditorReady) {
        return;
    }

    const title = noteTitle.value.trim();
    if (!title) {
        setFeedback(noteEditorStatus, "A note title is required.", "error");
        noteTitle.focus();
        return;
    }

    const payload = { title, content: noteContent.value };
    const isNewNote = noteEditorMode === "new";
    isSavingNote = true;
    setFeedback(noteEditorStatus, "Saving note...");
    updateNoteControls();

    try {
        const data = await requestNotesApi(
            isNewNote ? "/api/notes" : `/api/notes/${encodeURIComponent(selectedNoteId)}`,
            {
                method: isNewNote ? "POST" : "PATCH",
                body: JSON.stringify(payload),
            }
        );
        if (!data.note || !Number.isInteger(data.note.id)) {
            throw new Error("The server did not return the saved note.");
        }

        updateEditor(data.note, "existing");
        setFeedback(noteEditorStatus, "Note saved.");
        if (isNewNote) {
            notesSearch.value = "";
        }
        await loadNotes(notesSearch.value.trim());
    } catch (error) {
        setFeedback(
            noteEditorStatus,
            error instanceof Error ? error.message : "The note could not be saved.",
            "error"
        );
    } finally {
        isSavingNote = false;
        updateNoteControls();
    }
}

async function deleteSelectedNote() {
    if (
        isSavingNote ||
        isDeletingNote ||
        noteEditorMode !== "existing" ||
        !noteEditorReady
    ) {
        return;
    }

    const title = noteTitle.value.trim() || "this note";
    if (!window.confirm(`Delete "${title}"? This action cannot be undone.`)) {
        return;
    }

    const deletedNoteId = selectedNoteId;
    isDeletingNote = true;
    setFeedback(noteEditorStatus, "Deleting note...");
    updateNoteControls();
    try {
        await requestNotesApi(`/api/notes/${encodeURIComponent(deletedNoteId)}`, {
            method: "DELETE",
            body: JSON.stringify({ confirm: true }),
        });
        clearEditor();
        clearNotesSearchTimer();
        notesSearch.value = "";
        await loadNotes("");
        setFeedback(notesListStatus, "Note deleted.");
    } catch (error) {
        setFeedback(
            noteEditorStatus,
            error instanceof Error ? error.message : "The note could not be deleted.",
            "error"
        );
    } finally {
        isDeletingNote = false;
        updateNoteControls();
    }
}

function setReminderFeedback(element, message = "", state = "") {
    element.textContent = message;
    element.hidden = !message;
    if (state) {
        element.dataset.state = state;
    } else {
        delete element.dataset.state;
    }
}

function updateReminderControls() {
    const editorBusy =
        isSavingReminder ||
        isCompletingReminder ||
        isDeletingReminder;
    const editorUnavailable =
        reminderEditorMode === "existing" && !reminderEditorReady;
    const controlsDisabled = editorBusy || editorUnavailable;

    remindersSearch.disabled = editorBusy;
    createReminderButton.disabled = editorBusy;
    reminderTitle.disabled = controlsDisabled;
    reminderDescription.disabled = controlsDisabled;
    reminderDate.disabled = controlsDisabled;
    reminderTime.disabled = controlsDisabled;
    saveReminderButton.disabled = editorBusy || editorUnavailable;
    deleteReminderButton.disabled =
        editorBusy || editorUnavailable || reminderEditorMode !== "existing";
    completeReminderButton.disabled =
        editorBusy ||
        editorUnavailable ||
        reminderEditorMode !== "existing" ||
        completeReminderButton.dataset.status !== "Pending";

    remindersList.querySelectorAll(".reminder-list-item").forEach((item) => {
        item.disabled = editorBusy;
    });
}

function formatReminderDateTime(value) {
    if (typeof value !== "string" || !value) {
        return "Date unavailable";
    }
    const localDate = new Date(value);
    if (Number.isNaN(localDate.getTime())) {
        return value;
    }
    return new Intl.DateTimeFormat(undefined, {
        dateStyle: "medium",
        timeStyle: "short",
    }).format(localDate);
}

function splitReminderDateTime(value) {
    if (typeof value !== "string") {
        return { date: "", time: "" };
    }
    const match = value.match(/^(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2})/);
    return match
        ? { date: match[1], time: match[2] }
        : { date: "", time: "" };
}

function renderReminderCounts() {
    let pending = 0;
    let completed = 0;
    reminders.forEach((reminder) => {
        if (reminder.status === "Completed") {
            completed += 1;
        } else {
            pending += 1;
        }
    });
    pendingReminderCount.textContent = String(pending);
    completedReminderCount.textContent = String(completed);
}

function renderRemindersList() {
    remindersList.replaceChildren();
    const hasReminders = reminders.length > 0;
    remindersList.hidden = !hasReminders;
    remindersListEmpty.hidden = hasReminders;

    const emptyHeading = remindersListEmpty.querySelector("h2");
    const emptyMessage = remindersListEmpty.querySelector("p");
    if (remindersSearch.value.trim()) {
        emptyHeading.textContent = "No matching reminders";
        emptyMessage.textContent = "Try another search or create a new reminder.";
    } else {
        emptyHeading.textContent = "No reminders yet";
        emptyMessage.textContent = "Create a reminder to keep an important date and time in view.";
    }

    renderReminderCounts();

    reminders.forEach((reminder) => {
        const item = document.createElement("button");
        item.type = "button";
        item.className = "reminder-list-item";
        item.setAttribute("role", "listitem");
        item.setAttribute(
            "aria-pressed",
            String(reminder.id === selectedReminderId)
        );
        item.disabled =
            isSavingReminder ||
            isCompletingReminder ||
            isDeletingReminder;
        if (reminder.id === selectedReminderId) {
            item.classList.add("is-selected");
        }
        if (reminder.status === "Completed") {
            item.classList.add("is-completed");
        }

        const title = document.createElement("span");
        title.className = "reminder-list-title";
        title.textContent =
            typeof reminder.title === "string"
                ? reminder.title
                : "Untitled reminder";

        const scheduled = document.createElement("span");
        scheduled.className = "reminder-list-time";
        scheduled.textContent = formatReminderDateTime(reminder.reminder_at);

        const status = document.createElement("span");
        status.className = "reminder-status-badge";
        status.classList.add(
            reminder.status === "Completed"
                ? "reminder-status-completed"
                : "reminder-status-pending"
        );
        status.textContent =
            reminder.status === "Completed" ? "Completed" : "Pending";

        item.append(title, scheduled, status);
        item.addEventListener("click", () => selectReminder(reminder.id));
        remindersList.append(item);
    });
}

async function requestRemindersApi(url, options = {}) {
    const headers = {
        Accept: "application/json",
        ...(options.body ? { "Content-Type": "application/json" } : {}),
        ...(options.headers || {}),
    };
    const response = await fetch(url, { ...options, headers });
    let data = null;
    try {
        data = await response.json();
    } catch {
        data = null;
    }
    if (!response.ok) {
        throw new Error(
            data && typeof data.error === "string"
                ? data.error
                : "The reminder request could not be completed."
        );
    }
    if (!data || typeof data !== "object") {
        throw new Error("The server returned an invalid reminder response.");
    }
    return data;
}

async function loadReminders(query = remindersSearch.value.trim()) {
    const requestSequence = ++remindersRequestSequence;
    const searchQuery = query.trim();
    const url = searchQuery
        ? `/api/reminders?search=${encodeURIComponent(searchQuery)}`
        : "/api/reminders";

    remindersList.setAttribute("aria-busy", "true");
    setReminderFeedback(
        remindersListStatus,
        searchQuery ? "Searching reminders..." : "Loading reminders..."
    );
    try {
        const data = await requestRemindersApi(url);
        if (requestSequence !== remindersRequestSequence) {
            return;
        }
        if (!Array.isArray(data.reminders)) {
            throw new Error("The server returned an invalid reminders list.");
        }
        reminders = data.reminders;
        remindersLoaded = true;
        renderRemindersList();
        setReminderFeedback(remindersListStatus);
    } catch (error) {
        if (requestSequence === remindersRequestSequence) {
            setReminderFeedback(
                remindersListStatus,
                error instanceof Error
                    ? error.message
                    : "Reminders could not be loaded.",
                "error"
            );
        }
    } finally {
        if (requestSequence === remindersRequestSequence) {
            remindersList.setAttribute("aria-busy", "false");
        }
    }
}

function updateReminderEditor(reminder, mode) {
    selectedReminderId = mode === "existing" ? reminder.id : null;
    reminderEditorMode = mode;
    reminderEditorReady = true;
    reminderEditorDirty = false;
    reminderEditorEmpty.hidden = true;
    reminderEditorForm.hidden = false;
    reminderEditorState.textContent =
        mode === "new" ? "New reminder" : "Editing reminder";

    const dateTime = splitReminderDateTime(
        reminder ? reminder.reminder_at : ""
    );
    reminderTitle.value = reminder ? reminder.title : "";
    reminderDescription.value =
        reminder && typeof reminder.description === "string"
            ? reminder.description
            : "";
    reminderDate.value = dateTime.date;
    reminderTime.value = dateTime.time;
    completeReminderButton.dataset.status =
        reminder ? reminder.status || "Pending" : "Pending";
    completeReminderButton.hidden =
        mode !== "existing" ||
        completeReminderButton.dataset.status === "Completed";
    deleteReminderButton.hidden = mode !== "existing";

    setReminderFeedback(reminderEditorStatus);
    renderRemindersList();
    updateReminderControls();
}

function clearReminderEditor() {
    selectedReminderId = null;
    reminderEditorMode = "empty";
    reminderEditorReady = false;
    reminderEditorDirty = false;
    reminderEditorForm.hidden = true;
    reminderEditorEmpty.hidden = false;
    reminderTitle.value = "";
    reminderDescription.value = "";
    reminderDate.value = "";
    reminderTime.value = "";
    delete completeReminderButton.dataset.status;
    completeReminderButton.hidden = true;
    setReminderFeedback(reminderEditorStatus);
    renderRemindersList();
    updateReminderControls();
}

function confirmDiscardReminderChanges() {
    return (
        !reminderEditorDirty ||
        window.confirm("Discard your unsaved reminder changes?")
    );
}

async function selectReminder(reminderId) {
    if (
        isSavingReminder ||
        isCompletingReminder ||
        isDeletingReminder ||
        !confirmDiscardReminderChanges()
    ) {
        return;
    }
    if (
        reminderEditorMode === "existing" &&
        selectedReminderId === reminderId &&
        reminderEditorReady
    ) {
        return;
    }

    selectedReminderId = reminderId;
    reminderEditorMode = "existing";
    reminderEditorReady = false;
    reminderEditorDirty = false;
    reminderEditorEmpty.hidden = true;
    reminderEditorForm.hidden = false;
    reminderEditorState.textContent = "Loading reminder...";
    reminderTitle.value = "";
    reminderDescription.value = "";
    reminderDate.value = "";
    reminderTime.value = "";
    setReminderFeedback(reminderEditorStatus, "Loading reminder...");
    renderRemindersList();
    updateReminderControls();

    try {
        const data = await requestRemindersApi(
            `/api/reminders/${encodeURIComponent(reminderId)}`
        );
        if (
            selectedReminderId !== reminderId ||
            reminderEditorMode !== "existing"
        ) {
            return;
        }
        if (!data.reminder || data.reminder.id !== reminderId) {
            throw new Error("The selected reminder could not be loaded.");
        }
        updateReminderEditor(data.reminder, "existing");
    } catch (error) {
        if (
            selectedReminderId === reminderId &&
            reminderEditorMode === "existing"
        ) {
            reminderEditorReady = false;
            reminderEditorState.textContent = "Unable to load reminder";
            setReminderFeedback(
                reminderEditorStatus,
                error instanceof Error
                    ? error.message
                    : "The selected reminder could not be loaded.",
                "error"
            );
            updateReminderControls();
        }
    }
}

function startNewReminder() {
    if (
        isSavingReminder ||
        isCompletingReminder ||
        isDeletingReminder ||
        !confirmDiscardReminderChanges()
    ) {
        return;
    }
    if (remindersSearch.value) {
        window.clearTimeout(remindersSearchTimer);
        remindersSearchTimer = null;
        remindersSearch.value = "";
        if (remindersLoaded) {
            loadReminders("");
        }
    }
    updateReminderEditor(null, "new");
    reminderTitle.focus();
}

async function saveReminder(event) {
    event.preventDefault();
    if (
        isSavingReminder ||
        isCompletingReminder ||
        isDeletingReminder ||
        !reminderEditorReady
    ) {
        return;
    }

    const title = reminderTitle.value.trim();
    if (!title) {
        setReminderFeedback(
            reminderEditorStatus,
            "A reminder title is required.",
            "error"
        );
        reminderTitle.focus();
        return;
    }
    if (!reminderDate.value || !reminderTime.value) {
        setReminderFeedback(
            reminderEditorStatus,
            "A reminder date and time are required.",
            "error"
        );
        (reminderDate.value ? reminderTime : reminderDate).focus();
        return;
    }

    const reminderAt = `${reminderDate.value}T${reminderTime.value}`;
    const payload = {
        title,
        description: reminderDescription.value,
        reminder_at: reminderAt,
    };
    const isNewReminder = reminderEditorMode === "new";
    isSavingReminder = true;
    setReminderFeedback(reminderEditorStatus, "Saving reminder...");
    updateReminderControls();

    try {
        const data = await requestRemindersApi(
            isNewReminder
                ? "/api/reminders"
                : `/api/reminders/${encodeURIComponent(selectedReminderId)}`,
            {
                method: isNewReminder ? "POST" : "PATCH",
                body: JSON.stringify(payload),
            }
        );
        if (!data.reminder || !Number.isInteger(data.reminder.id)) {
            throw new Error("The server did not return the saved reminder.");
        }

        updateReminderEditor(data.reminder, "existing");
        setReminderFeedback(reminderEditorStatus, "Reminder saved.");
        if (isNewReminder) {
            remindersSearch.value = "";
        }
        await loadReminders(remindersSearch.value.trim());
    } catch (error) {
        setReminderFeedback(
            reminderEditorStatus,
            error instanceof Error
                ? error.message
                : "The reminder could not be saved.",
            "error"
        );
    } finally {
        isSavingReminder = false;
        updateReminderControls();
    }
}

async function completeSelectedReminder() {
    if (
        isSavingReminder ||
        isCompletingReminder ||
        isDeletingReminder ||
        reminderEditorMode !== "existing" ||
        !reminderEditorReady ||
        completeReminderButton.dataset.status !== "Pending"
    ) {
        return;
    }

    const completedReminderId = selectedReminderId;
    isCompletingReminder = true;
    setReminderFeedback(reminderEditorStatus, "Marking reminder completed...");
    updateReminderControls();
    try {
        const data = await requestRemindersApi(
            `/api/reminders/${encodeURIComponent(completedReminderId)}/complete`,
            { method: "PATCH" }
        );
        if (!data.reminder || data.reminder.id !== completedReminderId) {
            throw new Error("The server did not return the completed reminder.");
        }
        updateReminderEditor(data.reminder, "existing");
        setReminderFeedback(reminderEditorStatus, "Reminder marked completed.");
        await loadReminders(remindersSearch.value.trim());
    } catch (error) {
        setReminderFeedback(
            reminderEditorStatus,
            error instanceof Error
                ? error.message
                : "The reminder could not be completed.",
            "error"
        );
    } finally {
        isCompletingReminder = false;
        updateReminderControls();
    }
}

async function deleteSelectedReminder() {
    if (
        isSavingReminder ||
        isCompletingReminder ||
        isDeletingReminder ||
        reminderEditorMode !== "existing" ||
        !reminderEditorReady
    ) {
        return;
    }

    const title = reminderTitle.value.trim() || "this reminder";
    if (
        !window.confirm(
            `Delete "${title}"? This action cannot be undone.`
        )
    ) {
        return;
    }

    const deletedReminderId = selectedReminderId;
    isDeletingReminder = true;
    setReminderFeedback(reminderEditorStatus, "Deleting reminder...");
    updateReminderControls();
    try {
        await requestRemindersApi(
            `/api/reminders/${encodeURIComponent(deletedReminderId)}`,
            {
                method: "DELETE",
                body: JSON.stringify({ confirm: true }),
            }
        );
        clearReminderEditor();
        window.clearTimeout(remindersSearchTimer);
        remindersSearchTimer = null;
        remindersSearch.value = "";
        await loadReminders("");
        setReminderFeedback(remindersListStatus, "Reminder deleted.");
    } catch (error) {
        setReminderFeedback(
            reminderEditorStatus,
            error instanceof Error
                ? error.message
                : "The reminder could not be deleted.",
            "error"
        );
    } finally {
        isDeletingReminder = false;
        updateReminderControls();
    }
}

function setEventFeedback(element, message = "", state = "") {
    element.textContent = message;
    element.hidden = !message;
    if (state) {
        element.dataset.state = state;
    } else {
        delete element.dataset.state;
    }
}

function updateEventControls() {
    const editorBusy = isSavingEvent || isDeletingEvent;
    const editorUnavailable =
        eventEditorMode === "existing" && !eventEditorReady;
    const controlsDisabled = editorBusy || editorUnavailable;

    eventsSearch.disabled = editorBusy;
    createEventButton.disabled = editorBusy;
    eventTitle.disabled = controlsDisabled;
    eventDescription.disabled = controlsDisabled;
    eventStartTime.disabled = controlsDisabled;
    eventEndTime.disabled = controlsDisabled;
    saveEventButton.disabled = editorBusy || editorUnavailable;
    deleteEventButton.disabled =
        editorBusy || editorUnavailable || eventEditorMode !== "existing";

    eventsList.querySelectorAll(".event-list-item").forEach((item) => {
        item.disabled = editorBusy;
    });
}

function formatEventDateTime(value) {
    if (typeof value !== "string" || !value) {
        return "Time unavailable";
    }
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) {
        return value;
    }
    return new Intl.DateTimeFormat(undefined, {
        dateStyle: "medium",
        timeStyle: "short",
    }).format(date);
}

function toDatetimeLocalValue(value) {
    if (typeof value !== "string") {
        return "";
    }
    const match = value.match(
        /^(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2})/
    );
    return match ? `${match[1]}T${match[2]}` : "";
}

function renderEventsList() {
    eventsList.replaceChildren();
    const hasEvents = events.length > 0;
    eventsList.hidden = !hasEvents;
    eventsListEmpty.hidden = hasEvents;

    const emptyHeading = eventsListEmpty.querySelector("h2");
    const emptyMessage = eventsListEmpty.querySelector("p");
    if (eventsSearch.value.trim()) {
        emptyHeading.textContent = "No matching events";
        emptyMessage.textContent = "Try another search or add a new event.";
    } else {
        emptyHeading.textContent = "No events yet";
        emptyMessage.textContent = "Add an event to keep your schedule visible.";
    }

    events.forEach((event) => {
        const item = document.createElement("button");
        item.type = "button";
        item.className = "event-list-item";
        item.setAttribute("role", "listitem");
        item.setAttribute(
            "aria-pressed",
            String(event.id === selectedEventId)
        );
        item.disabled = isSavingEvent || isDeletingEvent;
        if (event.id === selectedEventId) {
            item.classList.add("is-selected");
        }

        const startDate = new Date(event.start_time);
        if (
            !Number.isNaN(startDate.getTime()) &&
            startDate.getTime() < Date.now()
        ) {
            item.classList.add("is-past");
        }

        const title = document.createElement("span");
        title.className = "event-list-title";
        title.textContent =
            typeof event.title === "string"
                ? event.title
                : "Untitled event";

        const start = document.createElement("span");
        start.className = "event-list-time";
        start.textContent = `Starts ${formatEventDateTime(event.start_time)}`;

        const end = document.createElement("span");
        end.className = "event-list-end";
        end.textContent =
            typeof event.end_time === "string" && event.end_time
                ? `Ends ${formatEventDateTime(event.end_time)}`
                : "End time not set";

        const description = document.createElement("span");
        description.className = "event-list-description";
        description.textContent =
            typeof event.description === "string" &&
            event.description.trim()
                ? event.description.replace(/\s+/g, " ").slice(0, 140)
                : "No description";

        const timing = document.createElement("span");
        timing.className = "event-time-range";
        timing.append(start, end);

        item.append(title, timing, description);
        item.addEventListener("click", () => selectEvent(event.id));
        eventsList.append(item);
    });
}

async function requestEventsApi(url, options = {}) {
    const headers = {
        Accept: "application/json",
        ...(options.body ? { "Content-Type": "application/json" } : {}),
        ...(options.headers || {}),
    };
    const response = await fetch(url, { ...options, headers });
    let data = null;
    try {
        data = await response.json();
    } catch {
        data = null;
    }
    if (!response.ok) {
        throw new Error(
            data && typeof data.error === "string"
                ? data.error
                : "The event request could not be completed."
        );
    }
    if (!data || typeof data !== "object") {
        throw new Error("The server returned an invalid event response.");
    }
    return data;
}

async function loadEvents(query = eventsSearch.value.trim()) {
    const requestSequence = ++eventsRequestSequence;
    const searchQuery = query.trim();
    const url = searchQuery
        ? `/api/events?search=${encodeURIComponent(searchQuery)}`
        : "/api/events";

    eventsList.setAttribute("aria-busy", "true");
    setEventFeedback(
        eventsListStatus,
        searchQuery ? "Searching events..." : "Loading events..."
    );
    try {
        const data = await requestEventsApi(url);
        if (requestSequence !== eventsRequestSequence) {
            return;
        }
        if (!Array.isArray(data.events)) {
            throw new Error("The server returned an invalid events list.");
        }
        events = data.events;
        eventsLoaded = true;
        renderEventsList();
        setEventFeedback(eventsListStatus);
    } catch (error) {
        if (requestSequence === eventsRequestSequence) {
            setEventFeedback(
                eventsListStatus,
                error instanceof Error
                    ? error.message
                    : "Events could not be loaded.",
                "error"
            );
        }
    } finally {
        if (requestSequence === eventsRequestSequence) {
            eventsList.setAttribute("aria-busy", "false");
        }
    }
}

function updateEventEditor(event, mode) {
    selectedEventId = mode === "existing" ? event.id : null;
    eventEditorMode = mode;
    eventEditorReady = true;
    eventEditorDirty = false;
    eventEditorEmpty.hidden = true;
    eventEditorForm.hidden = false;
    eventEditorState.textContent =
        mode === "new" ? "New event" : "Editing event";
    eventTitle.value = event ? event.title : "";
    eventDescription.value =
        event && typeof event.description === "string"
            ? event.description
            : "";
    eventStartTime.value =
        event ? toDatetimeLocalValue(event.start_time) : "";
    eventEndTime.value =
        event ? toDatetimeLocalValue(event.end_time) : "";
    deleteEventButton.hidden = mode !== "existing";
    setEventFeedback(eventEditorStatus);
    renderEventsList();
    updateEventControls();
}

function clearEventEditor() {
    selectedEventId = null;
    eventEditorMode = "empty";
    eventEditorReady = false;
    eventEditorDirty = false;
    eventEditorForm.hidden = true;
    eventEditorEmpty.hidden = false;
    eventTitle.value = "";
    eventDescription.value = "";
    eventStartTime.value = "";
    eventEndTime.value = "";
    setEventFeedback(eventEditorStatus);
    renderEventsList();
    updateEventControls();
}

function confirmDiscardEventChanges() {
    return (
        !eventEditorDirty ||
        window.confirm("Discard your unsaved event changes?")
    );
}

async function selectEvent(eventId) {
    if (
        isSavingEvent ||
        isDeletingEvent ||
        !confirmDiscardEventChanges()
    ) {
        return;
    }
    if (
        eventEditorMode === "existing" &&
        selectedEventId === eventId &&
        eventEditorReady
    ) {
        return;
    }

    selectedEventId = eventId;
    eventEditorMode = "existing";
    eventEditorReady = false;
    eventEditorDirty = false;
    eventEditorEmpty.hidden = true;
    eventEditorForm.hidden = false;
    eventEditorState.textContent = "Loading event...";
    eventTitle.value = "";
    eventDescription.value = "";
    eventStartTime.value = "";
    eventEndTime.value = "";
    setEventFeedback(eventEditorStatus, "Loading event...");
    renderEventsList();
    updateEventControls();

    try {
        const data = await requestEventsApi(
            `/api/events/${encodeURIComponent(eventId)}`
        );
        if (
            selectedEventId !== eventId ||
            eventEditorMode !== "existing"
        ) {
            return;
        }
        if (!data.event || data.event.id !== eventId) {
            throw new Error("The selected event could not be loaded.");
        }
        updateEventEditor(data.event, "existing");
    } catch (error) {
        if (
            selectedEventId === eventId &&
            eventEditorMode === "existing"
        ) {
            eventEditorReady = false;
            eventEditorState.textContent = "Unable to load event";
            setEventFeedback(
                eventEditorStatus,
                error instanceof Error
                    ? error.message
                    : "The selected event could not be loaded.",
                "error"
            );
            updateEventControls();
        }
    }
}

function startNewEvent() {
    if (
        isSavingEvent ||
        isDeletingEvent ||
        !confirmDiscardEventChanges()
    ) {
        return;
    }
    if (eventsSearch.value) {
        window.clearTimeout(eventsSearchTimer);
        eventsSearchTimer = null;
        eventsSearch.value = "";
        if (eventsLoaded) {
            loadEvents("");
        }
    }
    updateEventEditor(null, "new");
    eventTitle.focus();
}

async function saveEvent(event) {
    event.preventDefault();
    if (
        isSavingEvent ||
        isDeletingEvent ||
        !eventEditorReady
    ) {
        return;
    }

    const title = eventTitle.value.trim();
    if (!title) {
        setEventFeedback(
            eventEditorStatus,
            "An event title is required.",
            "error"
        );
        eventTitle.focus();
        return;
    }
    if (!eventStartTime.value) {
        setEventFeedback(
            eventEditorStatus,
            "An event start time is required.",
            "error"
        );
        eventStartTime.focus();
        return;
    }
    if (
        eventEndTime.value &&
        eventEndTime.value < eventStartTime.value
    ) {
        setEventFeedback(
            eventEditorStatus,
            "The end time cannot be earlier than the start time.",
            "error"
        );
        eventEndTime.focus();
        return;
    }

    const payload = {
        title,
        description: eventDescription.value,
        start_time: eventStartTime.value,
        end_time: eventEndTime.value || null,
    };
    const isNewEvent = eventEditorMode === "new";
    isSavingEvent = true;
    setEventFeedback(eventEditorStatus, "Saving event...");
    updateEventControls();

    try {
        const data = await requestEventsApi(
            isNewEvent
                ? "/api/events"
                : `/api/events/${encodeURIComponent(selectedEventId)}`,
            {
                method: isNewEvent ? "POST" : "PATCH",
                body: JSON.stringify(payload),
            }
        );
        if (!data.event || !Number.isInteger(data.event.id)) {
            throw new Error("The server did not return the saved event.");
        }
        updateEventEditor(data.event, "existing");
        setEventFeedback(eventEditorStatus, "Event saved.");
        if (isNewEvent) {
            eventsSearch.value = "";
        }
        await loadEvents(eventsSearch.value.trim());
    } catch (error) {
        setEventFeedback(
            eventEditorStatus,
            error instanceof Error
                ? error.message
                : "The event could not be saved.",
            "error"
        );
    } finally {
        isSavingEvent = false;
        updateEventControls();
    }
}

async function deleteSelectedEvent() {
    if (
        isSavingEvent ||
        isDeletingEvent ||
        eventEditorMode !== "existing" ||
        !eventEditorReady
    ) {
        return;
    }

    const title = eventTitle.value.trim() || "this event";
    if (
        !window.confirm(
            `Delete "${title}"? This action cannot be undone.`
        )
    ) {
        return;
    }

    const deletedEventId = selectedEventId;
    isDeletingEvent = true;
    setEventFeedback(eventEditorStatus, "Deleting event...");
    updateEventControls();
    try {
        await requestEventsApi(
            `/api/events/${encodeURIComponent(deletedEventId)}`,
            {
                method: "DELETE",
                body: JSON.stringify({ confirm: true }),
            }
        );
        clearEventEditor();
        window.clearTimeout(eventsSearchTimer);
        eventsSearchTimer = null;
        eventsSearch.value = "";
        await loadEvents("");
        setEventFeedback(eventsListStatus, "Event deleted.");
    } catch (error) {
        setEventFeedback(
            eventEditorStatus,
            error instanceof Error
                ? error.message
                : "The event could not be deleted.",
            "error"
        );
    } finally {
        isDeletingEvent = false;
        updateEventControls();
    }
}

function switchWorkspace(view) {
    if (
        view !== "assistant" &&
        view !== "notes" &&
        view !== "reminders" &&
        view !== "events"
    ) {
        return false;
    }
    if (activeView === "notes" && view !== "notes" && !confirmDiscardChanges()) {
        return false;
    }
    if (
        activeView === "reminders" &&
        view !== "reminders" &&
        !confirmDiscardReminderChanges()
    ) {
        return false;
    }
    if (
        activeView === "events" &&
        view !== "events" &&
        !confirmDiscardEventChanges()
    ) {
        return false;
    }

    activeView = view;
    assistantSection.hidden = view !== "assistant";
    notesSection.hidden = view !== "notes";
    remindersSection.hidden = view !== "reminders";
    eventsSection.hidden = view !== "events";
    pageTitle.textContent =
        view === "notes"
            ? "Notes"
            : view === "reminders"
                ? "Reminders"
                : view === "events"
                    ? "Events"
                    : "AI Assistant";
    document.title = `${pageTitle.textContent} | MyDay AI`;
    workspaceLinks.forEach((link) => {
        const isActive = link.dataset.view === view;
        link.classList.toggle("is-active", isActive);
        if (isActive) {
            link.setAttribute("aria-current", "page");
        } else {
            link.removeAttribute("aria-current");
        }
    });

    if (view === "notes" && !notesLoaded) {
        loadNotes();
    }
    if (view === "reminders" && !remindersLoaded) {
        loadReminders();
    }
    if (view === "events" && !eventsLoaded) {
        loadEvents();
    }
    return true;
}

notesSearch.addEventListener("input", () => {
    window.clearTimeout(notesSearchTimer);
    notesSearchTimer = window.setTimeout(() => loadNotes(), 250);
});

createNoteButton.addEventListener("click", startNewNote);
noteEditorForm.addEventListener("submit", saveNote);
deleteNoteButton.addEventListener("click", deleteSelectedNote);
[noteTitle, noteContent].forEach((field) => {
    field.addEventListener("input", () => {
        if (noteEditorReady && !isSavingNote && !isDeletingNote) {
            noteEditorDirty = true;
            setFeedback(noteEditorStatus);
        }
    });
});

remindersSearch.addEventListener("input", () => {
    window.clearTimeout(remindersSearchTimer);
    remindersSearchTimer = window.setTimeout(() => loadReminders(), 250);
});

createReminderButton.addEventListener("click", startNewReminder);
reminderEditorForm.addEventListener("submit", saveReminder);
completeReminderButton.addEventListener("click", completeSelectedReminder);
deleteReminderButton.addEventListener("click", deleteSelectedReminder);
[reminderTitle, reminderDescription, reminderDate, reminderTime].forEach(
    (field) => {
        field.addEventListener("input", () => {
            if (
                reminderEditorReady &&
                !isSavingReminder &&
                !isCompletingReminder &&
                !isDeletingReminder
            ) {
                reminderEditorDirty = true;
                setReminderFeedback(reminderEditorStatus);
            }
        });
    }
);

eventsSearch.addEventListener("input", () => {
    window.clearTimeout(eventsSearchTimer);
    eventsSearchTimer = window.setTimeout(() => loadEvents(), 250);
});

createEventButton.addEventListener("click", startNewEvent);
eventEditorForm.addEventListener("submit", saveEvent);
deleteEventButton.addEventListener("click", deleteSelectedEvent);
[eventTitle, eventDescription, eventStartTime, eventEndTime].forEach(
    (field) => {
        field.addEventListener("input", () => {
            if (
                eventEditorReady &&
                !isSavingEvent &&
                !isDeletingEvent
            ) {
                eventEditorDirty = true;
                setEventFeedback(eventEditorStatus);
            }
        });
    }
);

function setSidebarOpen(isOpen) {
    appShell.classList.toggle("sidebar-open", isOpen);
    menuToggle.setAttribute("aria-expanded", String(isOpen));
    menuToggle.setAttribute("aria-label", isOpen ? "Close navigation" : "Open navigation");
}

menuToggle.addEventListener("click", () => {
    setSidebarOpen(menuToggle.getAttribute("aria-expanded") !== "true");
});

sidebarScrim.addEventListener("click", () => setSidebarOpen(false));

document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
        setSidebarOpen(false);
    }
});

document.querySelectorAll(".primary-nav a").forEach((link) => {
    link.addEventListener("click", (event) => {
        const view = link.dataset.view;
        if (view) {
            event.preventDefault();
            if (switchWorkspace(view)) {
                window.history.replaceState(null, "", `#${view}`);
            }
        }
        setSidebarOpen(false);
    });
});

switchWorkspace(
    window.location.hash === "#notes"
        ? "notes"
        : window.location.hash === "#reminders"
            ? "reminders"
            : window.location.hash === "#events"
                ? "events"
                : "assistant"
);
loadConversationHistory();
