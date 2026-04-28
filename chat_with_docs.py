import os
from dataclasses import dataclass

import chromadb
import ollama


@dataclass(frozen=True)
class ChatConfig:
    db_dir: str = "chroma_db"
    collection_name: str = "my_docs"
    embedding_model: str = "embeddinggemma"
    chat_model: str = "llama3.2:3b"
    top_k: int = 7


@dataclass(frozen=True)
class RetrievedChunk:
    source: str
    chunk_index: int
    text: str


SYSTEM_PROMPT = """You are a document-grounded assistant.
Use only the provided context snippets.
Give informative answers with clear explanations.
Rules:
1) Do not invent facts.
2) Cite evidence inline using [source:chunk_index].
3) If context is insufficient, say exactly what is missing.
4) Prefer complete and structured answers over one-liners.
5) If you output code, always wrap it in triple backticks and include the language."""

OLLAMA_URL = (os.getenv("OLLAMA_BASE_URL") or os.getenv("OLLAMA_HOST") or "").strip()
OLLAMA_CLIENT = ollama.Client(host=OLLAMA_URL) if OLLAMA_URL else ollama.Client()


def get_query_embedding(text: str, model: str) -> list[float]:
    response = OLLAMA_CLIENT.embed(model=model, input=text)
    return response["embeddings"][0]


def retrieve_chunks(collection, question: str, config: ChatConfig) -> list[RetrievedChunk]:
    query_embedding = get_query_embedding(question, model=config.embedding_model)
    results = collection.query(
        query_embeddings=[query_embedding],
        n_results=config.top_k,
        include=["documents", "metadatas"],
    )

    documents = results.get("documents", [[]])[0]
    metadatas = results.get("metadatas", [[]])[0]

    chunks: list[RetrievedChunk] = []
    for document, metadata in zip(documents, metadatas):
        meta = metadata or {}
        chunks.append(
            RetrievedChunk(
                source=str(meta.get("source", "unknown")),
                chunk_index=int(meta.get("chunk_index", -1)),
                text=document,
            )
        )
    return chunks


def build_context(chunks: list[RetrievedChunk]) -> str:
    parts = []
    for chunk in chunks:
        parts.append(f"[{chunk.source}:{chunk.chunk_index}]\n{chunk.text}")
    return "\n\n".join(parts)


def ask_question(collection, question: str, config: ChatConfig) -> str:
    chunks = retrieve_chunks(collection, question, config)
    if not chunks:
        return "I could not find relevant context in the indexed documents."

    context = build_context(chunks)
    user_prompt = f"""Question:
{question}

Context snippets:
{context}

Response format:
- Direct answer first.
- Add key details and examples from context.
- End with a short 'Sources used' line."""

    response = OLLAMA_CLIENT.chat(
        model=config.chat_model,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
        options={"temperature": 0.2},
    )
    return response["message"]["content"]


def main() -> None:
    config = ChatConfig()
    client = chromadb.PersistentClient(path=config.db_dir)
    collection = client.get_collection(name=config.collection_name)

    print("Local document chat is ready.")
    print("Type 'exit' to quit.\n")

    while True:
        question = input("You: ").strip()
        if question.lower() in {"exit", "quit"}:
            break
        if not question:
            continue

        try:
            answer = ask_question(collection, question, config)
            print(f"\nAssistant: {answer}\n")
        except Exception as exc:
            print(f"\nError: {exc}\n")


if __name__ == "__main__":
    main()
