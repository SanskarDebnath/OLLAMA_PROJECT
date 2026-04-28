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

const availableModels = (() => {
    const source = document.getElementById("availableModelsData");
    if (!source) return [];
    try {
        const parsed = JSON.parse(source.textContent || "[]");
        return Array.isArray(parsed) ? parsed : [];
    } catch (error) {
        return [];
    }
})();

const defaultModelName = (() => {
    const source = document.getElementById("defaultModelData");
    if (!source) return "";
    try {
        return JSON.parse(source.textContent || "\"\"");
    } catch (error) {
        return "";
    }
})();

const currentPageName = (() => {
    const source = document.getElementById("currentPageData");
    if (!source) return "chat";
    try {
        return JSON.parse(source.textContent || "\"chat\"");
    } catch (error) {
        return "chat";
    }
})();

const STORAGE_KEYS = {
    preferredModel: "chatapp.preferredModel",
    typingAnimation: "chatapp.typingAnimation",
    enterToSend: "chatapp.enterToSend",
};

function getStoredValue(key, fallback) {
    try {
        const value = window.localStorage.getItem(key);
        return value === null ? fallback : value;
    } catch (error) {
        return fallback;
    }
}

function setStoredValue(key, value) {
    try {
        window.localStorage.setItem(key, value);
    } catch (error) {
        return;
    }
}

function getStoredBoolean(key, fallback) {
    const value = getStoredValue(key, fallback ? "true" : "false");
    return value === "true";
}

const state = {
    user: null,
    threads: [],
    currentThreadId: null,
    isSending: false,
    isUploading: false,
    initialized: false,
    currentPage: currentPageName || "chat",
    selectedModel: getStoredValue(STORAGE_KEYS.preferredModel, defaultModelName || (availableModels[0] ? availableModels[0].name : "")),
    pendingImageFile: null,
    pendingImageUrl: "",
    typingAnimationEnabled: getStoredBoolean(STORAGE_KEYS.typingAnimation, true),
    enterToSendEnabled: getStoredBoolean(STORAGE_KEYS.enterToSend, true),
};

const authGate = document.getElementById("authGate");
const pageSections = Array.from(document.querySelectorAll(".page-section"));
const pageLinks = Array.from(document.querySelectorAll("[data-page-link]"));
const authUsername = document.getElementById("authUsername");
const authPassword = document.getElementById("authPassword");
const authStatus = document.getElementById("authStatus");
const loginBtn = document.getElementById("loginBtn");
const registerBtn = document.getElementById("registerBtn");
const logoutBtn = document.getElementById("logoutBtn");
const currentUsername = document.getElementById("currentUsername");

const threadList = document.getElementById("threadList");
const threadTitle = document.getElementById("threadTitle");
const newThreadBtn = document.getElementById("newThreadBtn");
const deleteAllThreadsBtn = document.getElementById("deleteAllThreadsBtn");
const chatBox = document.getElementById("chatBox");
const chatForm = document.getElementById("chatForm");
const messageInput = document.getElementById("messageInput");
const sendButton = document.getElementById("sendButton");
const modelPill = document.getElementById("modelPill");
const modelSelect = document.getElementById("modelSelect");
const attachFileButton = document.getElementById("attachFileButton");
const attachImageButton = document.getElementById("attachImageButton");
const composerDocumentInput = document.getElementById("composerDocumentInput");
const composerImageInput = document.getElementById("composerImageInput");
const imagePreview = document.getElementById("imagePreview");
const uploadStatus = document.getElementById("uploadStatusInline");
const modelsSummaryPill = document.getElementById("modelsSummaryPill");
const modelsLibrary = document.getElementById("modelsLibrary");
const preferredModelSummary = document.getElementById("preferredModelSummary");
const typingAnimationToggle = document.getElementById("typingAnimationToggle");
const enterToSendToggle = document.getElementById("enterToSendToggle");
const settingsRuntimeStats = document.getElementById("settingsRuntimeStats");
const profileStatusPill = document.getElementById("profileStatusPill");
const profileStats = document.getElementById("profileStats");
const profileUsageStats = document.getElementById("profileUsageStats");
const profilePreferences = document.getElementById("profilePreferences");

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

function setAuthStatus(message) {
    if (authStatus) {
        authStatus.textContent = message || "";
    }
}

function getSelectedModel() {
    return availableModels.find((item) => item.name === state.selectedModel) || availableModels[0] || null;
}

function formatFileSize(bytes) {
    const size = Number(bytes) || 0;
    if (size < 1024) return `${size} B`;
    if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`;
    return `${(size / (1024 * 1024)).toFixed(1)} MB`;
}

function setCurrentUser(user) {
    state.user = user || null;
    currentUsername.textContent = user && user.username ? user.username : "Guest";
    document.body.classList.toggle("auth-locked", !state.user);
    updateComposerState();
    renderUtilityPages();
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
    sendButton.textContent = sending ? "Generating..." : "Send";
    updateComposerState();
}

function setUploadingState(uploading) {
    state.isUploading = uploading;
    attachFileButton.classList.toggle("loading", uploading);
    updateComposerState();
}

function updateModelPill() {
    if (!modelPill) return;
    const selectedModel = getSelectedModel();
    if (!selectedModel) {
        modelPill.textContent = "Mongo history";
        return;
    }
    modelPill.textContent = `${selectedModel.label} + Mongo history`;
}

function setSelectedModel(modelName) {
    const nextModel = availableModels.find((item) => item.name === modelName) || availableModels[0] || null;
    if (!nextModel) return;

    state.selectedModel = nextModel.name;
    setStoredValue(STORAGE_KEYS.preferredModel, nextModel.name);

    if (modelSelect) {
        modelSelect.value = nextModel.name;
    }

    updateModelPill();
    updateComposerState();
    renderUtilityPages();
}

function updateComposerState() {
    const selectedModel = getSelectedModel();
    const isUserReady = Boolean(state.user);
    const isBusy = state.isSending || state.isUploading;
    const supportsImages = Boolean(selectedModel && selectedModel.supports_images);

    sendButton.disabled = state.isSending || !isUserReady;
    attachFileButton.disabled = isBusy || !isUserReady;
    composerDocumentInput.disabled = isBusy || !isUserReady;

    if (attachImageButton) {
        attachImageButton.disabled = isBusy || !isUserReady || !supportsImages;
        attachImageButton.title = supportsImages ? "Attach image" : "Select a vision model to attach images";
    }
    if (composerImageInput) {
        composerImageInput.disabled = isBusy || !isUserReady || !supportsImages;
    }
    if (modelSelect) {
        modelSelect.disabled = state.isSending || !isUserReady;
    }
}

function formatDate(value) {
    if (!value) return "Not available";
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return value;
    return date.toLocaleString();
}

function renderStatStack(container, items) {
    if (!container) return;
    container.innerHTML = items
        .map(
            (item) => `
                <div class="stat-row">
                    <span class="stat-label">${escapeHtml(item.label)}</span>
                    <strong class="stat-value">${escapeHtml(item.value)}</strong>
                </div>
            `
        )
        .join("");
}

function syncSettingsInputs() {
    if (typingAnimationToggle) {
        typingAnimationToggle.checked = state.typingAnimationEnabled;
    }
    if (enterToSendToggle) {
        enterToSendToggle.checked = state.enterToSendEnabled;
    }
}

function setCurrentPage(pageName, options = {}) {
    const nextPage = ["chat", "models", "settings", "profile"].includes(pageName) ? pageName : "chat";
    const nextUrl = nextPage === "chat" ? "/" : `/${nextPage}/`;

    state.currentPage = nextPage;
    document.body.dataset.currentPage = nextPage;

    pageSections.forEach((section) => {
        section.classList.toggle("active", section.id === `${nextPage}Page`);
    });
    pageLinks.forEach((link) => {
        link.classList.toggle("active", link.dataset.pageLink === nextPage);
    });

    if (!options.skipHistory && window.location.pathname !== nextUrl) {
        window.history.pushState({ page: nextPage }, "", nextUrl);
    }

    if (nextPage === "chat") {
        setTimeout(scrollToBottom, 0);
    }
}

function renderPreferredModelSummary() {
    const selectedModel = getSelectedModel();
    renderStatStack(preferredModelSummary, [
        { label: "Preferred model", value: selectedModel ? selectedModel.label : "Unavailable" },
        { label: "Vision support", value: selectedModel && selectedModel.supports_images ? "Enabled" : "Disabled" },
        { label: "Composer sync", value: "Active" },
    ]);
}

function renderModelsLibrary() {
    if (!modelsLibrary) return;

    const selectedModel = getSelectedModel();
    modelsLibrary.innerHTML = availableModels
        .map((model) => {
            const isActive = selectedModel && selectedModel.name === model.name;
            return `
                <article class="model-card ${isActive ? "active" : ""}">
                    <div class="model-card-copy">
                        <p class="model-card-name">${escapeHtml(model.label)}</p>
                        <p class="model-card-meta">${escapeHtml(model.name)}</p>
                    </div>
                    <div class="model-card-badges">
                        <span class="model-badge">${model.supports_images ? "Vision" : "Text"}</span>
                        <button type="button" class="model-select-btn" data-model-name="${escapeHtml(model.name)}">
                            ${isActive ? "Selected" : "Use Model"}
                        </button>
                    </div>
                </article>
            `;
        })
        .join("");

    if (modelsSummaryPill) {
        modelsSummaryPill.textContent = `${availableModels.length} local models`;
    }
    renderPreferredModelSummary();
}

function renderSettingsPage() {
    const selectedModel = getSelectedModel();
    renderStatStack(settingsRuntimeStats, [
        { label: "Default chat model", value: selectedModel ? selectedModel.name : "Unavailable" },
        { label: "Available models", value: String(availableModels.length) },
        { label: "Typing animation", value: state.typingAnimationEnabled ? "On" : "Off" },
        { label: "Enter to send", value: state.enterToSendEnabled ? "On" : "Off" },
    ]);
}

function renderProfilePage() {
    const selectedModel = getSelectedModel();
    const totalMessages = state.threads.reduce((sum, thread) => sum + (thread.message_count || 0), 0);
    const totalDocuments = state.threads.reduce((sum, thread) => sum + (thread.document_count || 0), 0);

    if (profileStatusPill) {
        profileStatusPill.textContent = state.user ? `${state.user.username} active` : "Guest session";
    }

    renderStatStack(profileStats, [
        { label: "Username", value: state.user?.username || "Guest" },
        { label: "Created", value: formatDate(state.user?.created_at) },
        { label: "Last login", value: formatDate(state.user?.last_login_at) },
    ]);

    renderStatStack(profileUsageStats, [
        { label: "Threads", value: String(state.threads.length) },
        { label: "Messages", value: String(totalMessages) },
        { label: "Documents", value: String(totalDocuments) },
    ]);

    renderStatStack(profilePreferences, [
        { label: "Preferred model", value: selectedModel ? selectedModel.label : "Unavailable" },
        { label: "Image prompts", value: selectedModel && selectedModel.supports_images ? "Available" : "Unavailable" },
        { label: "Typing animation", value: state.typingAnimationEnabled ? "Enabled" : "Disabled" },
        { label: "Enter to send", value: state.enterToSendEnabled ? "Enabled" : "Disabled" },
    ]);
}

function renderUtilityPages() {
    renderModelsLibrary();
    renderSettingsPage();
    renderProfilePage();
}

function renderPendingImage() {
    if (!imagePreview) return;

    if (!state.pendingImageFile || !state.pendingImageUrl) {
        imagePreview.innerHTML = "";
        imagePreview.classList.add("hidden");
        return;
    }

    imagePreview.classList.remove("hidden");
    imagePreview.innerHTML = `
        <img src="${state.pendingImageUrl}" alt="">
        <div class="image-preview-copy">
            <strong>${escapeHtml(state.pendingImageFile.name)}</strong>
            <span>${formatFileSize(state.pendingImageFile.size)}</span>
        </div>
        <button type="button" class="image-preview-remove">Remove</button>
    `;
}

function clearPendingImage() {
    if (state.pendingImageUrl) {
        URL.revokeObjectURL(state.pendingImageUrl);
    }
    state.pendingImageFile = null;
    state.pendingImageUrl = "";
    if (composerImageInput) {
        composerImageInput.value = "";
    }
    renderPendingImage();
}

function setPendingImage(file) {
    clearPendingImage();
    state.pendingImageFile = file;
    state.pendingImageUrl = URL.createObjectURL(file);
    renderPendingImage();
}

function populateModelSelect() {
    if (!modelSelect) return;

    modelSelect.innerHTML = availableModels
        .map((model) => `<option value="${escapeHtml(model.name)}">${escapeHtml(model.label)}</option>`)
        .join("");

    setSelectedModel(state.selectedModel || (availableModels[0] ? availableModels[0].name : ""));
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
    if (!state.user) {
        threadList.innerHTML = '<div class="thread-empty">Login to load your threads.</div>';
        return;
    }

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

function appendAttachments(wrapper, attachments) {
    const attachmentItems = Array.isArray(attachments) ? attachments : [];
    if (!attachmentItems.length) return;

    const bar = document.createElement("div");
    bar.className = "attachment-bar";

    attachmentItems.forEach((attachment) => {
        if (!attachment || !attachment.name) return;

        const chip = document.createElement("span");
        chip.className = "attachment-chip";
        const attachmentKind = attachment.kind === "image" ? "Image" : "File";
        chip.textContent = `${attachmentKind}: ${attachment.name}`;
        bar.appendChild(chip);
    });

    if (bar.children.length) {
        wrapper.appendChild(bar);
    }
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

function appendMessageMeta(wrapper, message) {
    if (!message || message.role !== "assistant") return;

    const metaParts = [];
    if (message.model) {
        metaParts.push(message.model);
    }
    if (message.fallback_from_model) {
        metaParts.push(`fallback from ${message.fallback_from_model}`);
    }
    if (typeof message.response_time_ms === "number") {
        metaParts.push(`${(message.response_time_ms / 1000).toFixed(2)}s`);
    }
    if (!metaParts.length) return;

    const meta = document.createElement("div");
    meta.className = "message-meta";
    meta.textContent = metaParts.join(" | ");
    wrapper.appendChild(meta);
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
    appendAttachments(wrapper, message.attachments);
    appendSources(wrapper, message.sources);
    appendMessageMeta(wrapper, message);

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
    appendAttachments(wrapper, message.attachments);
    appendSources(wrapper, message.sources);
    appendMessageMeta(wrapper, message);
    scrollToBottom();
}

function renderMessages(messages) {
    chatBox.innerHTML = "";
    if (!state.user) {
        chatBox.innerHTML = `
            <div class="message-empty">
                <h3>User access enabled</h3>
                <p>Login or register to open your Mongo-backed chat history.</p>
            </div>
        `;
        return;
    }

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
        const error = new Error(message);
        error.status = response.status;
        throw error;
    }
    return data;
}

async function loadAuthStatus() {
    const data = await apiRequest("/api/auth/status/");
    setCurrentUser(data.user || null);
    authGate.classList.toggle("hidden", Boolean(data.authenticated));
    return data.user || null;
}

async function refreshThreads() {
    if (!state.user) {
        state.threads = [];
        renderThreads();
        renderUtilityPages();
        return;
    }
    const data = await apiRequest("/api/threads/");
    state.threads = data.threads || [];
    renderThreads();
    setThreadTitle();
    renderUtilityPages();
}

async function loadThreadMessages(threadId) {
    const data = await apiRequest(`/api/threads/${threadId}/messages/`);
    renderMessages(data.messages || []);
}

async function selectThread(threadId) {
    if (!state.user) return;
    state.currentThreadId = threadId;
    setUploadStatus("");
    renderThreads();
    setThreadTitle();
    await loadThreadMessages(threadId);
}

async function createThread() {
    if (!state.user) {
        authGate.classList.remove("hidden");
        setAuthStatus("Login required.");
        return null;
    }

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
    return data.thread;
}

async function deleteAllThreads() {
    if (!state.user || state.isSending || state.isUploading) return;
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
    if (!state.user) {
        authGate.classList.remove("hidden");
        setAuthStatus("Login required.");
        return;
    }

    const text = messageInput.value.trim();
    const selectedModel = getSelectedModel();
    const attachedImage = state.pendingImageFile;

    if (state.isSending) return;
    if (!text && !attachedImage) return;
    if (!selectedModel) {
        setUploadStatus("No model is available.");
        return;
    }
    if (attachedImage && !selectedModel.supports_images) {
        setUploadStatus("Selected model does not support image prompts.");
        return;
    }

    if (!state.currentThreadId) {
        const newThread = await createThread();
        if (!newThread) return;
    }

    const effectiveText = text || "Please analyze the attached image.";
    const formData = new FormData();
    formData.append("message", text);
    formData.append("model", selectedModel.name);
    if (attachedImage) {
        formData.append("image", attachedImage);
    }

    messageInput.value = "";
    autosizeComposer();
    clearPendingImage();
    appendMessage({
        role: "user",
        content: effectiveText,
        sources: [],
        attachments: attachedImage ? [{ kind: "image", name: attachedImage.name, file_size: attachedImage.size }] : [],
    });
    showTyping();
    setSendingState(true);

    try {
        const data = await apiRequest(`/api/threads/${state.currentThreadId}/messages/`, {
            method: "POST",
            headers: {
                "X-CSRFToken": getCSRFToken(),
            },
            body: formData,
        });

        clearTyping();
        if (state.typingAnimationEnabled) {
            await appendAssistantMessageWithTyping(data.assistant_message);
        } else {
            appendMessage(data.assistant_message);
        }
        await refreshThreads();
        setThreadTitle();
    } catch (error) {
        clearTyping();
        appendMessage({
            role: "assistant",
            content: error.message || "Could not send message.",
            sources: [],
        });
        if (error.status === 401) {
            setCurrentUser(null);
            authGate.classList.remove("hidden");
        }
    } finally {
        setSendingState(false);
    }
}

async function uploadDocument(file) {
    if (!state.user) {
        authGate.classList.remove("hidden");
        setAuthStatus("Login required.");
        return;
    }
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

async function runAuth(endpoint) {
    const username = authUsername.value.trim();
    const password = authPassword.value;

    if (!username || !password) {
        setAuthStatus("Username and password are required.");
        return;
    }

    loginBtn.disabled = true;
    registerBtn.disabled = true;
    setAuthStatus(endpoint.includes("register") ? "Creating account..." : "Signing in...");

    try {
        const data = await apiRequest(endpoint, {
            method: "POST",
            headers: {
                "Content-Type": "application/json",
                "X-CSRFToken": getCSRFToken(),
            },
            body: JSON.stringify({ username, password }),
        });
        setCurrentUser(data.user);
        authGate.classList.add("hidden");
        authPassword.value = "";
        setAuthStatus("");
        await bootstrapWorkspace();
    } catch (error) {
        setAuthStatus(error.message || "Authentication failed.");
    } finally {
        loginBtn.disabled = false;
        registerBtn.disabled = false;
    }
}

async function logout() {
    try {
        await apiRequest("/api/auth/logout/", {
            method: "POST",
            headers: {
                "X-CSRFToken": getCSRFToken(),
            },
        });
    } catch (error) {
        setUploadStatus(error.message || "Logout failed.");
    }

    state.user = null;
    state.threads = [];
    state.currentThreadId = null;
    setCurrentUser(null);
    clearPendingImage();
    authGate.classList.remove("hidden");
    renderThreads();
    renderMessages([]);
    setThreadTitle();
}

async function bootstrapWorkspace() {
    if (!state.user) {
        renderThreads();
        renderMessages([]);
        setThreadTitle();
        return;
    }

    await refreshThreads();
    if (state.threads.length) {
        await selectThread(state.threads[0].id);
    } else {
        renderMessages([]);
        await createThread();
    }
}

chatForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    await sendMessage();
});

pageLinks.forEach((link) => {
    link.addEventListener("click", (event) => {
        const nextPage = link.dataset.pageLink;
        if (!nextPage) return;
        event.preventDefault();
        setCurrentPage(nextPage);
    });
});

if (modelSelect) {
    modelSelect.addEventListener("change", () => {
        setSelectedModel(modelSelect.value);
        if (state.pendingImageFile && !getSelectedModel()?.supports_images) {
            setUploadStatus("Selected model does not support images. Switch to a vision model or remove the image.");
        } else if (state.pendingImageFile) {
            setUploadStatus(`${state.pendingImageFile.name} is ready for ${getSelectedModel().label}.`);
        }
    });
}

messageInput.addEventListener("input", autosizeComposer);
messageInput.addEventListener("keydown", async (event) => {
    if (!state.enterToSendEnabled) return;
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
    if (!state.user) {
        authGate.classList.remove("hidden");
        setAuthStatus("Login required.");
        return;
    }
    if (!state.currentThreadId) {
        setUploadStatus("Create a thread first.");
        return;
    }
    composerDocumentInput.click();
});

if (attachImageButton) {
    attachImageButton.addEventListener("click", () => {
        if (state.isSending || state.isUploading) return;
        if (!state.user) {
            authGate.classList.remove("hidden");
            setAuthStatus("Login required.");
            return;
        }
        if (!getSelectedModel()?.supports_images) {
            setUploadStatus("Select a vision model to attach images.");
            return;
        }
        composerImageInput.click();
    });
}

composerDocumentInput.addEventListener("change", async (event) => {
    const file = event.target.files && event.target.files[0] ? event.target.files[0] : null;
    if (!file) return;
    await uploadDocument(file);
});

if (composerImageInput) {
    composerImageInput.addEventListener("change", (event) => {
        const file = event.target.files && event.target.files[0] ? event.target.files[0] : null;
        if (!file) return;
        if (!file.type.startsWith("image/")) {
            setUploadStatus("Select a PNG, JPG, or WEBP image.");
            composerImageInput.value = "";
            return;
        }
        if (file.size > 8 * 1024 * 1024) {
            setUploadStatus("Image is too large. Keep it under 8 MB.");
            composerImageInput.value = "";
            return;
        }
        setPendingImage(file);
        setUploadStatus(`${file.name} is ready for ${getSelectedModel().label}.`);
    });
}

if (imagePreview) {
    imagePreview.addEventListener("click", (event) => {
        const removeButton = event.target.closest(".image-preview-remove");
        if (!removeButton) return;
        clearPendingImage();
        setUploadStatus("Image removed.");
    });
}

if (modelsLibrary) {
    modelsLibrary.addEventListener("click", (event) => {
        const button = event.target.closest("[data-model-name]");
        if (!button) return;
        setSelectedModel(button.dataset.modelName);
        setUploadStatus(`${getSelectedModel().label} is now the preferred model.`);
    });
}

if (typingAnimationToggle) {
    typingAnimationToggle.addEventListener("change", () => {
        state.typingAnimationEnabled = Boolean(typingAnimationToggle.checked);
        setStoredValue(STORAGE_KEYS.typingAnimation, String(state.typingAnimationEnabled));
        renderUtilityPages();
    });
}

if (enterToSendToggle) {
    enterToSendToggle.addEventListener("change", () => {
        state.enterToSendEnabled = Boolean(enterToSendToggle.checked);
        setStoredValue(STORAGE_KEYS.enterToSend, String(state.enterToSendEnabled));
        renderUtilityPages();
    });
}

window.addEventListener("popstate", () => {
    const path = window.location.pathname.replace(/^\/+|\/+$/g, "");
    const pageFromPath = path || "chat";
    setCurrentPage(pageFromPath, { skipHistory: true });
});

newThreadBtn.addEventListener("click", async () => {
    if (!state.user) {
        authGate.classList.remove("hidden");
        setAuthStatus("Login required.");
        return;
    }
    setUploadStatus("Fresh thread created.");
    await createThread();
});

if (deleteAllThreadsBtn) {
    deleteAllThreadsBtn.addEventListener("click", async () => {
        await deleteAllThreads();
    });
}

if (loginBtn) {
    loginBtn.addEventListener("click", async () => {
        await runAuth("/api/auth/login/");
    });
}

if (registerBtn) {
    registerBtn.addEventListener("click", async () => {
        await runAuth("/api/auth/register/");
    });
}

if (logoutBtn) {
    logoutBtn.addEventListener("click", async () => {
        await logout();
    });
}

if (authPassword) {
    authPassword.addEventListener("keydown", async (event) => {
        if (event.key === "Enter") {
            event.preventDefault();
            await runAuth("/api/auth/login/");
        }
    });
}

async function init() {
    populateModelSelect();
    syncSettingsInputs();
    autosizeComposer();
    renderThreads();
    renderMessages([]);
    setThreadTitle();
    renderUtilityPages();
    setCurrentPage(state.currentPage, { skipHistory: true });
    updateComposerState();
    await loadAuthStatus();
    await bootstrapWorkspace();
    state.initialized = true;
}

init().catch(() => {
    chatBox.innerHTML = '<div class="message-empty"><h3>Startup failed</h3><p>Could not initialize chat workspace.</p></div>';
});
