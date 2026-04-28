from __future__ import annotations

import math
import os
from io import BytesIO
from typing import Any

from . import mongo_store

CHUNK_SIZE = 800
CHUNK_OVERLAP = 100
MEMORY_MESSAGE_LIMIT = 14
EMBED_MODEL = "embeddinggemma"
DEFAULT_MODEL_CANDIDATES = [
    "llama3.2:3b",
    "qwen2.5:7b",
    "mistral:7b",
    "llava:7b",
]
VISION_MODEL_HINTS = (
    "vision",
    "llava",
    "bakllava",
    "moondream",
    "minicpm-v",
    "qwen2.5vl",
    "qwen2-vl",
    "gemma3",
)

SYSTEM_PROMPT = """
You are a helpful, concise assistant.
Use prior chat messages as conversation memory.
If document context is provided, prioritize factual accuracy from it.
If no document context exists for the question, answer normally from your general knowledge.
When you provide code, always return it in fenced markdown code blocks with a language tag.
"""

VISION_SYSTEM_PROMPT = """
You are analyzing an attached image or screenshot.
Answer the user's question using the image first.
If visible text exists, read and summarize it carefully.
If the image is unclear, say what is unclear instead of guessing.
Do not answer with only symbols, punctuation, or one-word noise.
Prefer a direct summary first, then brief supporting details.
"""

OLLAMA_URL = (os.getenv("OLLAMA_BASE_URL") or os.getenv("OLLAMA_HOST") or "").strip()
OLLAMA_CLIENT = None


def is_model_vision_capable(model_name: str) -> bool:
    normalized = (model_name or "").strip().lower()
    return any(hint in normalized for hint in VISION_MODEL_HINTS)


def _model_label(model_name: str) -> str:
    name = (model_name or "").strip()
    if not name:
        return "Unknown model"

    base_name = name.split(":", 1)[0].replace("-", " ").replace("_", " ")
    version = name.split(":", 1)[1] if ":" in name else ""
    label = " ".join(part.capitalize() for part in base_name.split())
    if version:
        label = f"{label} {version}"
    if is_model_vision_capable(name):
        label = f"{label} (Vision)"
    return label


def get_available_chat_models() -> list[dict[str, Any]]:
    configured_models = [item.strip() for item in os.getenv("OLLAMA_CHAT_MODELS", "").split(",") if item.strip()]
    candidates = configured_models or DEFAULT_MODEL_CANDIDATES

    models: list[dict[str, Any]] = []
    seen: set[str] = set()

    for model_name in candidates:
        if model_name in seen:
            continue
        seen.add(model_name)
        models.append(
            {
                "name": model_name,
                "label": _model_label(model_name),
                "supports_images": is_model_vision_capable(model_name),
            }
        )

    return models


AVAILABLE_CHAT_MODELS = get_available_chat_models()
CHAT_MODEL = (os.getenv("OLLAMA_DEFAULT_CHAT_MODEL") or AVAILABLE_CHAT_MODELS[0]["name"]).strip()


def resolve_chat_model(requested_model: str | None) -> dict[str, Any]:
    available = {item["name"]: item for item in AVAILABLE_CHAT_MODELS}
    requested_name = (requested_model or "").strip()

    if requested_name in available:
        return available[requested_name]
    if CHAT_MODEL in available:
        return available[CHAT_MODEL]
    return AVAILABLE_CHAT_MODELS[0]


def get_ollama_client():
    global OLLAMA_CLIENT
    if OLLAMA_CLIENT is not None:
        return OLLAMA_CLIENT

    try:
        import ollama
    except ImportError as exc:
        raise RuntimeError("The 'ollama' package is not installed in the active Python environment.") from exc

    OLLAMA_CLIENT = ollama.Client(host=OLLAMA_URL) if OLLAMA_URL else ollama.Client()
    return OLLAMA_CLIENT


def delete_user_thread_data(user_id):
    return mongo_store.delete_threads_for_user(user_id)


def read_txt_bytes(file_bytes: bytes) -> str:
    return file_bytes.decode("utf-8", errors="ignore")


def read_pdf_bytes(file_bytes: bytes) -> str:
    from pypdf import PdfReader

    reader = PdfReader(BytesIO(file_bytes))
    return "\n".join((page.extract_text() or "") for page in reader.pages)


def read_docx_bytes(file_bytes: bytes) -> str:
    from docx import Document

    doc = Document(BytesIO(file_bytes))
    return "\n".join(paragraph.text for paragraph in doc.paragraphs)


def load_file_content(filename: str, file_bytes: bytes) -> str:
    suffix = os.path.splitext(filename)[1].lower()
    if suffix == ".txt":
        return read_txt_bytes(file_bytes)
    if suffix == ".pdf":
        return read_pdf_bytes(file_bytes)
    if suffix == ".docx":
        return read_docx_bytes(file_bytes)
    return ""


def chunk_text(text: str, chunk_size: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP):
    text = " ".join(text.split())
    chunks = []
    start = 0

    while start < len(text):
        end = start + chunk_size
        chunk = text[start:end]
        if chunk.strip():
            chunks.append(chunk)
        start += chunk_size - overlap

    return chunks


def embed_text(text: str):
    response = get_ollama_client().embed(model=EMBED_MODEL, input=text)
    return response["embeddings"][0]


def _attachment_note(metadata: dict[str, Any] | None) -> str:
    if not isinstance(metadata, dict):
        return ""

    attachments = metadata.get("attachments")
    if not isinstance(attachments, list):
        return ""

    image_names = [item.get("name", "image") for item in attachments if isinstance(item, dict) and item.get("kind") == "image"]
    if not image_names:
        return ""

    attachment_names = ", ".join(image_names[:3])
    if len(image_names) > 3:
        attachment_names = f"{attachment_names}, +{len(image_names) - 3} more"
    return f"[Attached image: {attachment_names}]"


def _build_thread_memory(user_id, thread_id, limit: int = MEMORY_MESSAGE_LIMIT):
    messages = mongo_store.get_recent_messages(user_id, thread_id, limit)
    serialized_messages = []

    for item in messages:
        content = item.get("content", "")
        attachment_note = _attachment_note(item.get("metadata"))
        if attachment_note:
            content = f"{content}\n\n{attachment_note}".strip()
        serialized_messages.append({"role": item["role"], "content": content})

    return serialized_messages


def _is_low_quality_image_answer(answer: str) -> bool:
    text = (answer or "").strip()
    if not text:
        return True

    alnum_chars = [ch for ch in text if ch.isalnum()]
    if len(alnum_chars) >= 3:
        return False

    allowed_noise = {'"', "'", "`", ".", ",", ":", ";", "?", "!", "$", "-", "_", "(", ")"}
    if all(ch in allowed_noise for ch in text):
        return True

    return len(text) <= 2


def _cosine_similarity(vector_a: list[float], vector_b: list[float]) -> float:
    numerator = sum(a * b for a, b in zip(vector_a, vector_b))
    denominator_a = math.sqrt(sum(a * a for a in vector_a))
    denominator_b = math.sqrt(sum(b * b for b in vector_b))
    denominator = denominator_a * denominator_b
    if denominator == 0:
        return 0.0
    return numerator / denominator


def _retrieve_thread_context(thread_id, question: str, top_k: int = 4):
    chunks = mongo_store.list_thread_chunks(thread_id)
    if not chunks:
        return "", []

    query_embedding = embed_text(question)
    scored_chunks = []
    for chunk in chunks:
        embedding = chunk.get("embedding") or []
        if not embedding:
            continue
        scored_chunks.append((_cosine_similarity(query_embedding, embedding), chunk))

    scored_chunks.sort(key=lambda item: item[0], reverse=True)
    top_chunks = [item[1] for item in scored_chunks[:top_k] if item[0] > 0]

    context_parts = []
    sources = []
    for chunk in top_chunks:
        source = chunk.get("source", "unknown")
        chunk_index = chunk.get("chunk_index", "?")
        sources.append({"source": source, "chunk": chunk_index})
        context_parts.append(f"[Source: {source} | Chunk: {chunk_index}]\n{chunk.get('text', '')}")

    return "\n\n".join(context_parts), sources


def index_thread_document(document: dict):
    file_bytes = mongo_store.get_document_bytes(document)
    content = load_file_content(document["original_name"], file_bytes)

    if not content.strip():
        mongo_store.update_document_status(document["_id"], "failed", 0)
        return {"success": False, "message": "Unsupported or empty file."}

    chunks = chunk_text(content)
    embeddings = [embed_text(chunk) for chunk in chunks]

    mongo_store.replace_document_chunks(
        document["user_id"],
        document["thread_id"],
        document["_id"],
        document["original_name"],
        chunks,
        embeddings,
    )
    mongo_store.update_document_status(document["_id"], "ready", len(chunks))
    document["status"] = "ready"
    document["indexed_chunks"] = len(chunks)

    return {
        "success": True,
        "chunks": len(chunks),
        "message": f"Indexed {len(chunks)} chunks from {document['original_name']}.",
    }


def generate_thread_answer(
    user_id,
    thread_id,
    question: str,
    question_already_in_memory: bool = False,
    chat_model: str | None = None,
    image_bytes: bytes | None = None,
):
    model_entry = resolve_chat_model(chat_model)
    context, sources = _retrieve_thread_context(thread_id, question)
    messages = [{"role": "system", "content": SYSTEM_PROMPT.strip()}]

    if image_bytes:
        messages.append({"role": "system", "content": VISION_SYSTEM_PROMPT.strip()})

    if context:
        messages.append(
            {
                "role": "system",
                "content": f"Document context for this thread:\n{context}",
            }
        )

    messages.extend(_build_thread_memory(user_id, thread_id))
    current_user_message = {"role": "user", "content": question}

    if image_bytes:
        current_user_message["images"] = [image_bytes]

    if question_already_in_memory:
        if image_bytes:
            for message in reversed(messages):
                if message.get("role") != "user":
                    continue
                if (message.get("content") or "").strip() == question.strip():
                    message["images"] = [image_bytes]
                    break
            else:
                messages.append(current_user_message)
    else:
        messages.append(current_user_message)

    response = get_ollama_client().chat(model=model_entry["name"], messages=messages)
    answer = response.get("message", {}).get("content", "").strip()

    if image_bytes and _is_low_quality_image_answer(answer):
        retry_messages = list(messages)
        retry_messages.append(
            {
                "role": "system",
                "content": (
                    "Retry the answer. Give a usable response with 2-5 sentences. "
                    "State the main context of the image, then mention any visible text or key objects."
                ),
            }
        )
        retry_response = get_ollama_client().chat(model=model_entry["name"], messages=retry_messages)
        retry_answer = retry_response.get("message", {}).get("content", "").strip()
        if retry_answer:
            response = retry_response
            answer = retry_answer

    return {
        "answer": answer or "I could not generate a response right now.",
        "sources": sources,
        "model": response.get("model") or model_entry["name"],
        "embedding_model": EMBED_MODEL,
        "used_document_context": bool(context),
    }
