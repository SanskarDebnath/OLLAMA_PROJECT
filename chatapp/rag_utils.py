from pathlib import Path
from uuid import uuid4

import chromadb
import ollama
from docx import Document
from pypdf import PdfReader

from .models import ChatMessage, ChatThread, ThreadDocument

DB_DIR = "chroma_db"
COLLECTION_NAME = "thread_docs"
CHUNK_SIZE = 800
CHUNK_OVERLAP = 100
MEMORY_MESSAGE_LIMIT = 14
EMBED_MODEL = "embeddinggemma"
CHAT_MODEL = "llama3.2:3b"

SYSTEM_PROMPT = """
You are a helpful, concise assistant.
Use prior chat messages as conversation memory.
If document context is provided, prioritize factual accuracy from it.
If no document context exists for the question, answer normally from your general knowledge.
When you provide code, always return it in fenced markdown code blocks with a language tag.
"""


def get_collection():
    client = chromadb.PersistentClient(path=DB_DIR)
    return client.get_or_create_collection(name=COLLECTION_NAME)


def delete_thread_vectors(thread_ids):
    if not thread_ids:
        return 0

    collection = get_collection()
    failures = 0

    for thread_id in thread_ids:
        try:
            collection.delete(where={"thread_id": str(thread_id)})
        except Exception:
            failures += 1

    return failures


def read_txt(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="ignore")


def read_pdf(path: Path) -> str:
    reader = PdfReader(str(path))
    return "\n".join((page.extract_text() or "") for page in reader.pages)


def read_docx(path: Path) -> str:
    doc = Document(str(path))
    return "\n".join(p.text for p in doc.paragraphs)


def load_file(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix == ".txt":
        return read_txt(path)
    if suffix == ".pdf":
        return read_pdf(path)
    if suffix == ".docx":
        return read_docx(path)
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
    response = ollama.embed(model=EMBED_MODEL, input=text)
    return response["embeddings"][0]


def _build_thread_memory(thread: ChatThread, limit: int = MEMORY_MESSAGE_LIMIT):
    messages = list(thread.messages.order_by("-created_at")[:limit])
    messages.reverse()
    return [{"role": item.role, "content": item.content} for item in messages]


def _retrieve_thread_context(thread_id: int, question: str, top_k: int = 4):
    query_embedding = embed_text(question)
    collection = get_collection()

    results = collection.query(
        query_embeddings=[query_embedding],
        n_results=top_k,
        where={"thread_id": str(thread_id)},
    )

    documents = results.get("documents", [[]])[0]
    metadatas = results.get("metadatas", [[]])[0]

    context_parts = []
    sources = []

    for doc, meta in zip(documents, metadatas):
        source = meta.get("source", "unknown")
        chunk_index = meta.get("chunk_index", "?")
        sources.append({"source": source, "chunk": chunk_index})
        context_parts.append(f"[Source: {source} | Chunk: {chunk_index}]\n{doc}")

    return "\n\n".join(context_parts), sources


def index_thread_document(document: ThreadDocument):
    path = Path(document.file.path)
    content = load_file(path)

    if not content.strip():
        document.status = ThreadDocument.STATUS_FAILED
        document.indexed_chunks = 0
        document.save(update_fields=["status", "indexed_chunks"])
        return {"success": False, "message": "Unsupported or empty file."}

    chunks = chunk_text(content)
    collection = get_collection()

    ids = []
    embeddings = []
    metadatas = []

    for chunk_index, chunk in enumerate(chunks):
        ids.append(f"chunk_{uuid4().hex}")
        embeddings.append(embed_text(chunk))
        metadatas.append(
            {
                "thread_id": str(document.thread_id),
                "document_id": document.id,
                "source": document.original_name,
                "chunk_index": chunk_index,
            }
        )

    collection.add(ids=ids, embeddings=embeddings, documents=chunks, metadatas=metadatas)

    document.status = ThreadDocument.STATUS_READY
    document.indexed_chunks = len(chunks)
    document.save(update_fields=["status", "indexed_chunks"])

    return {
        "success": True,
        "chunks": len(chunks),
        "message": f"Indexed {len(chunks)} chunks from {document.original_name}.",
    }


def generate_thread_answer(thread: ChatThread, question: str):
    has_thread_docs = thread.documents.filter(status=ThreadDocument.STATUS_READY).exists()
    context, sources = ("", [])
    if has_thread_docs:
        context, sources = _retrieve_thread_context(thread.id, question)

    messages = [{"role": ChatMessage.ROLE_SYSTEM, "content": SYSTEM_PROMPT.strip()}]
    if context:
        messages.append(
            {
                "role": ChatMessage.ROLE_SYSTEM,
                "content": f"Document context for this thread:\n{context}",
            }
        )

    messages.extend(_build_thread_memory(thread))
    messages.append({"role": ChatMessage.ROLE_USER, "content": question})

    response = ollama.chat(model=CHAT_MODEL, messages=messages)
    answer = response.get("message", {}).get("content", "").strip()

    return {"answer": answer or "I could not generate a response right now.", "sources": sources}
