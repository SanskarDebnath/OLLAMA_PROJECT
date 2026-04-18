function getCSRFToken() {
    const tokenInput = document.querySelector("#csrfTokenForm [name=csrfmiddlewaretoken]");
    return tokenInput ? tokenInput.value : "";
}

function escapeHtml(text) {
    const map = {
        "&": "&amp;",
        "<": "&lt;",
        ">": "&gt;",
        '"': "&quot;",
        "'": "&#039;",
    };
    return String(text || "").replace(/[&<>"']/g, (m) => map[m]);
}

function applyListFormatting(html) {
    const lines = html.split("\n");
    const output = [];
    let inUnorderedList = false;
    let inOrderedList = false;

    const closeLists = () => {
        if (inUnorderedList) {
            output.push("</ul>");
            inUnorderedList = false;
        }
        if (inOrderedList) {
            output.push("</ol>");
            inOrderedList = false;
        }
    };

    lines.forEach((line) => {
        const unorderedMatch = line.match(/^\s*[-*]\s+(.+)$/);
        if (unorderedMatch) {
            if (!inUnorderedList) {
                closeLists();
                output.push("<ul>");
                inUnorderedList = true;
            }
            output.push(`<li>${unorderedMatch[1]}</li>`);
            return;
        }

        const orderedMatch = line.match(/^\s*\d+\.\s+(.+)$/);
        if (orderedMatch) {
            if (!inOrderedList) {
                closeLists();
                output.push("<ol>");
                inOrderedList = true;
            }
            output.push(`<li>${orderedMatch[1]}</li>`);
            return;
        }

        closeLists();
        output.push(line);
    });

    closeLists();
    return output.join("\n");
}

function parseAssistantContent(text) {
    const normalized = String(text || "").replace(/\r\n?/g, "\n");
    const codeBlocks = [];

    const textWithoutCode = normalized.replace(/```([\w#+\-.]*)[ \t]*\n([\s\S]*?)```/g, (_, lang, code) => {
        const token = `__CODE_BLOCK_${codeBlocks.length}__`;
        codeBlocks.push({
            language: (lang || "text").trim() || "text",
            code: code.replace(/\n$/, ""),
        });
        return token;
    });

    let html = escapeHtml(textWithoutCode);

    html = html.replace(/^###\s+(.+)$/gm, "<h3>$1</h3>");
    html = html.replace(/^##\s+(.+)$/gm, "<h2>$1</h2>");
    html = html.replace(/^#\s+(.+)$/gm, "<h1>$1</h1>");
    html = html.replace(/^&gt;\s?(.*)$/gm, "<blockquote>$1</blockquote>");
    html = html.replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>");
    html = html.replace(/`([^`]+)`/g, "<code class=\"inline-code\">$1</code>");
    html = applyListFormatting(html);

    const blockMarkup = html
        .split(/\n{2,}/)
        .map((part) => part.trim())
        .filter(Boolean)
        .map((part) => {
            if (part.includes("__CODE_BLOCK_")) return part;
            if (/^\s*<(h1|h2|h3|ul|ol|blockquote)/.test(part)) return part;
            return `<p>${part.replace(/\n/g, "<br>")}</p>`;
        })
        .join("");

    let finalHtml = blockMarkup;
    codeBlocks.forEach((block, index) => {
        const token = `__CODE_BLOCK_${index}__`;
        const safeLang = escapeHtml(block.language);
        const safeCode = escapeHtml(block.code);
        const codeHtml = `
            <div class="code-block">
                <div class="code-toolbar">
                    <span class="code-language">${safeLang}</span>
                    <button type="button" class="copy-code-btn">Copy</button>
                </div>
                <pre><code>${safeCode}</code></pre>
            </div>
        `;
        finalHtml = finalHtml.replace(token, codeHtml);
    });

    return finalHtml;
}

const state = {
    threads: [],
    currentThreadId: null,
    isSending: false,
    isUploading: false,
};

const threadList = document.getElementById("threadList");
const threadTitle = document.getElementById("threadTitle");
const newThreadBtn = document.getElementById("newThreadBtn");
const deleteAllThreadsBtn = document.getElementById("deleteAllThreadsBtn");
const chatBox = document.getElementById("chatBox");
const chatForm = document.getElementById("chatForm");
const messageInput = document.getElementById("messageInput");
const sendButton = document.getElementById("sendButton");
const attachFileButton = document.getElementById("attachFileButton");
const composerDocumentInput = document.getElementById("composerDocumentInput");
const uploadStatus = document.getElementById("uploadStatusInline");

function clearChatEmptyState() {
    const emptyState = chatBox.querySelector(".message-empty");
    if (emptyState) {
        emptyState.remove();
    }
}

function setUploadStatus(message) {
    if (uploadStatus) {
        uploadStatus.textContent = message || "";
        uploadStatus.classList.toggle("visible", Boolean(message));
    }
}

function setThreadTitle() {
    const current = state.threads.find((item) => item.id === state.currentThreadId);
    threadTitle.textContent = current ? current.title : "New chat";
}

function autosizeComposer() {
    messageInput.style.height = "0px";
    messageInput.style.height = `${Math.min(messageInput.scrollHeight, 200)}px`;
}

function setSendingState(sending) {
    state.isSending = sending;
    sendButton.disabled = sending;
    sendButton.textContent = sending ? "Generating..." : "Send";
}

function setUploadingState(uploading) {
    state.isUploading = uploading;
    attachFileButton.disabled = uploading;
    composerDocumentInput.disabled = uploading;
    attachFileButton.classList.toggle("loading", uploading);
}

function scrollToBottom() {
    chatBox.scrollTop = chatBox.scrollHeight;
}

function wait(ms) {
    return new Promise((resolve) => setTimeout(resolve, ms));
}

const TYPING_BASE_DELAY_MS = 34;
const TYPING_PUNCTUATION_DELAY_MS = 70;

function renderThreads() {
    if (!state.threads.length) {
        threadList.innerHTML = '<div class="thread-empty">No threads yet.</div>';
        return;
    }

    threadList.innerHTML = "";
    state.threads.forEach((thread) => {
        const item = document.createElement("button");
        item.type = "button";
        item.className = `thread-item ${thread.id === state.currentThreadId ? "active" : ""}`;
        item.innerHTML = `
            <span class="thread-item-title">${escapeHtml(thread.title)}</span>
            <span class="thread-item-meta">${thread.message_count} msgs - ${thread.document_count} docs</span>
        `;
        item.addEventListener("click", () => selectThread(thread.id));
        threadList.appendChild(item);
    });
}

function appendSources(wrapper, sources) {
    const sourceItems = Array.isArray(sources) ? sources : [];
    if (!sourceItems.length) return;

    const sourceBar = document.createElement("div");
    sourceBar.className = "source-bar";
    const seen = new Set();

    sourceItems.forEach((source) => {
        if (!source || !source.source) return;
        const key = `${source.source}::${source.chunk}`;
        if (seen.has(key)) return;
        seen.add(key);

        const chip = document.createElement("span");
        chip.className = "source-chip";
        chip.textContent = `${source.source} - chunk ${source.chunk}`;
        sourceBar.appendChild(chip);
    });

    if (sourceBar.children.length) {
        wrapper.appendChild(sourceBar);
    }
}

function appendMessage(message) {
    clearChatEmptyState();

    const roleClass = ["user", "assistant", "system"].includes(message.role) ? message.role : "assistant";
    const wrapper = document.createElement("article");
    wrapper.className = `message ${roleClass}`;

    const bubble = document.createElement("div");
    bubble.className = "message-bubble";

    if (roleClass === "assistant") {
        bubble.classList.add("rich-content");
        bubble.innerHTML = parseAssistantContent(message.content);
    } else {
        bubble.innerHTML = escapeHtml(message.content).replace(/\n/g, "<br>");
    }

    wrapper.appendChild(bubble);
    appendSources(wrapper, message.sources);

    chatBox.appendChild(wrapper);
    scrollToBottom();
}

async function appendAssistantMessageWithTyping(message) {
    clearChatEmptyState();

    const wrapper = document.createElement("article");
    wrapper.className = "message assistant";

    const bubble = document.createElement("div");
    bubble.className = "message-bubble typing-reveal";
    const typedTextNode = document.createTextNode("");
    const cursor = document.createElement("span");
    cursor.className = "type-cursor";
    cursor.textContent = "|";

    bubble.appendChild(typedTextNode);
    bubble.appendChild(cursor);
    wrapper.appendChild(bubble);
    chatBox.appendChild(wrapper);
    scrollToBottom();

    const fullText = String(message.content || "");
    let index = 0;

    while (index < fullText.length) {
        const remaining = fullText.length - index;
        const step = remaining > 520 ? 3 : remaining > 240 ? 2 : 1;
        index = Math.min(fullText.length, index + step);
        typedTextNode.textContent = fullText.slice(0, index);
        scrollToBottom();

        const lastChar = typedTextNode.textContent[typedTextNode.textContent.length - 1] || "";
        const extraDelay = /[.,!?]/.test(lastChar) ? TYPING_PUNCTUATION_DELAY_MS : 0;
        await wait(TYPING_BASE_DELAY_MS + extraDelay);
    }

    cursor.remove();
    bubble.classList.remove("typing-reveal");
    bubble.classList.add("rich-content");
    bubble.innerHTML = parseAssistantContent(fullText);
    appendSources(wrapper, message.sources);
    scrollToBottom();
}

function renderMessages(messages) {
    chatBox.innerHTML = "";
    if (!messages.length) {
        chatBox.innerHTML = `
            <div class="message-empty">
                <h3>Start a generative thread</h3>
                <p>Ask normally, and attach documents only when this thread needs grounded answers.</p>
            </div>
        `;
        return;
    }

    messages.forEach((message) => appendMessage(message));
}

function showTyping() {
    clearChatEmptyState();

    const typing = document.createElement("div");
    typing.id = "typingIndicator";
    typing.className = "typing";
    typing.innerHTML = "<span></span><span></span><span></span>";
    chatBox.appendChild(typing);
    scrollToBottom();
}

function clearTyping() {
    const typing = document.getElementById("typingIndicator");
    if (typing) typing.remove();
}

async function apiRequest(url, options = {}) {
    const response = await fetch(url, options);
    const data = await response.json().catch(() => ({}));
    if (!response.ok || data.success === false) {
        const message = data.message || `Request failed (${response.status}).`;
        throw new Error(message);
    }
    return data;
}

async function refreshThreads() {
    const data = await apiRequest("/api/threads/");
    state.threads = data.threads || [];
    renderThreads();
    setThreadTitle();
}

async function loadThreadMessages(threadId) {
    const data = await apiRequest(`/api/threads/${threadId}/messages/`);
    renderMessages(data.messages || []);
}

async function selectThread(threadId) {
    state.currentThreadId = threadId;
    setUploadStatus("");
    renderThreads();
    setThreadTitle();
    await loadThreadMessages(threadId);
}

async function createThread() {
    const data = await apiRequest("/api/threads/", {
        method: "POST",
        headers: {
            "Content-Type": "application/json",
            "X-CSRFToken": getCSRFToken(),
        },
        body: JSON.stringify({}),
    });

    await refreshThreads();
    await selectThread(data.thread.id);
}

async function deleteAllThreads() {
    if (state.isSending || state.isUploading) return;
    if (!state.threads.length) {
        setUploadStatus("No threads to delete.");
        setTimeout(() => setUploadStatus(""), 1800);
        return;
    }

    const confirmed = window.confirm("Delete all threads? This cannot be undone.");
    if (!confirmed) return;

    if (deleteAllThreadsBtn) {
        deleteAllThreadsBtn.disabled = true;
        deleteAllThreadsBtn.textContent = "Deleting...";
    }

    try {
        const data = await apiRequest("/api/threads/", {
            method: "DELETE",
            headers: {
                "X-CSRFToken": getCSRFToken(),
            },
        });

        state.currentThreadId = null;
        await refreshThreads();
        renderMessages([]);
        setUploadStatus(data.message || "All threads deleted.");
        setTimeout(() => setUploadStatus(""), 2400);
    } catch (error) {
        setUploadStatus(error.message || "Delete failed.");
    } finally {
        if (deleteAllThreadsBtn) {
            deleteAllThreadsBtn.disabled = false;
            deleteAllThreadsBtn.textContent = "Delete All";
        }
    }
}

async function sendMessage() {
    const text = messageInput.value.trim();
    if (!text || state.isSending) return;

    if (!state.currentThreadId) {
        await createThread();
    }

    messageInput.value = "";
    autosizeComposer();
    appendMessage({ role: "user", content: text, sources: [] });
    showTyping();
    setSendingState(true);

    try {
        const data = await apiRequest(`/api/threads/${state.currentThreadId}/messages/`, {
            method: "POST",
            headers: {
                "Content-Type": "application/json",
                "X-CSRFToken": getCSRFToken(),
            },
            body: JSON.stringify({ message: text }),
        });

        clearTyping();
        await appendAssistantMessageWithTyping(data.assistant_message);
        await refreshThreads();
        renderThreads();
        setThreadTitle();
    } catch (error) {
        clearTyping();
        appendMessage({
            role: "assistant",
            content: error.message || "Could not send message.",
            sources: [],
        });
    } finally {
        setSendingState(false);
    }
}

async function uploadDocument(file) {
    if (state.isUploading) return;
    if (!state.currentThreadId) {
        setUploadStatus("Create a thread first.");
        return;
    }
    if (!file) {
        setUploadStatus("Select a file first.");
        return;
    }

    const formData = new FormData();
    formData.append("document", file);
    setUploadingState(true);
    setUploadStatus(`Uploading ${file.name} and indexing...`);

    try {
        const data = await apiRequest(`/api/threads/${state.currentThreadId}/documents/`, {
            method: "POST",
            headers: {
                "X-CSRFToken": getCSRFToken(),
            },
            body: formData,
        });
        setUploadStatus(data.message || "Document indexed.");
        if (data.system_message) {
            appendMessage(data.system_message);
        }
        composerDocumentInput.value = "";
        await refreshThreads();
        setTimeout(() => setUploadStatus(""), 2200);
    } catch (error) {
        const failureText = error.message || "Upload failed.";
        setUploadStatus(failureText);
        appendMessage({ role: "system", content: `Upload failed: ${file.name}. ${failureText}` });
    } finally {
        setUploadingState(false);
    }
}

chatForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    await sendMessage();
});

messageInput.addEventListener("input", autosizeComposer);
messageInput.addEventListener("keydown", async (event) => {
    if (event.key !== "Enter" || event.shiftKey) return;
    event.preventDefault();
    await sendMessage();
});

chatBox.addEventListener("click", async (event) => {
    const button = event.target.closest(".copy-code-btn");
    if (!button) return;

    const codeElement = button.closest(".code-block")?.querySelector("code");
    const codeText = codeElement ? codeElement.textContent : "";
    if (!codeText) return;

    try {
        await navigator.clipboard.writeText(codeText);
        const originalLabel = button.textContent;
        button.textContent = "Copied";
        setTimeout(() => {
            button.textContent = originalLabel;
        }, 1200);
    } catch (error) {
        button.textContent = "Failed";
        setTimeout(() => {
            button.textContent = "Copy";
        }, 1200);
    }
});

attachFileButton.addEventListener("click", () => {
    if (state.isUploading) return;
    if (!state.currentThreadId) {
        setUploadStatus("Create a thread first.");
        return;
    }
    composerDocumentInput.click();
});

composerDocumentInput.addEventListener("change", async (event) => {
    const file = event.target.files && event.target.files[0] ? event.target.files[0] : null;
    if (!file) return;
    await uploadDocument(file);
});

newThreadBtn.addEventListener("click", async () => {
    setUploadStatus("Fresh thread created.");
    await createThread();
});

if (deleteAllThreadsBtn) {
    deleteAllThreadsBtn.addEventListener("click", async () => {
        await deleteAllThreads();
    });
}

async function init() {
    autosizeComposer();
    await refreshThreads();
    if (state.threads.length) {
        await selectThread(state.threads[0].id);
    } else {
        await createThread();
    }
}

init().catch(() => {
    chatBox.innerHTML = '<div class="message-empty"><h3>Startup failed</h3><p>Could not initialize chat workspace.</p></div>';
});

