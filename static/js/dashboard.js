const chatForm = document.querySelector("#chat-form");
const chatInput = document.querySelector("#chat-input");
const chatMessages = document.querySelector("#chat-messages");
const chatHistory = document.querySelector("#chat-history");
const chatLive = document.querySelector("#chat-live");
const sendButton = chatForm.querySelector(".send-button");
const appShell = document.querySelector(".app-shell");
const menuToggle = document.querySelector(".menu-toggle");
const sidebarScrim = document.querySelector(".sidebar-scrim");

let isSending = false;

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
    link.addEventListener("click", () => setSidebarOpen(false));
});

loadConversationHistory();
