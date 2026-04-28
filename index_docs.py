import os
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter
from uuid import uuid4

import chromadb
import ollama
from docx import Document
from pypdf import PdfReader


@dataclass(frozen=True)
class IndexConfig:
    data_dir: Path = Path("data")
    db_dir: str = "chroma_db"
    collection_name: str = "my_docs"
    embedding_model: str = "embeddinggemma"
    chunk_size: int = 900
    chunk_overlap: int = 150
    supported_suffixes: tuple[str, ...] = (".txt", ".pdf", ".docx")


@dataclass(frozen=True)
class ChunkRecord:
    source: str
    chunk_index: int
    text: str


OLLAMA_URL = (os.getenv("OLLAMA_BASE_URL") or os.getenv("OLLAMA_HOST") or "").strip()
OLLAMA_CLIENT = ollama.Client(host=OLLAMA_URL) if OLLAMA_URL else ollama.Client()


def read_txt(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="ignore")


def read_pdf(path: Path) -> str:
    reader = PdfReader(str(path))
    return "\n".join(page.extract_text() or "" for page in reader.pages)


def read_docx(path: Path) -> str:
    doc = Document(str(path))
    return "\n".join(paragraph.text for paragraph in doc.paragraphs)


def load_file(path: Path) -> str:
    readers = {
        ".txt": read_txt,
        ".pdf": read_pdf,
        ".docx": read_docx,
    }
    reader = readers.get(path.suffix.lower())
    return reader(path) if reader else ""


def chunk_text(text: str, chunk_size: int, overlap: int) -> list[str]:
    if overlap >= chunk_size:
        raise ValueError("chunk_overlap must be smaller than chunk_size")

    normalized = " ".join(text.split())
    if not normalized:
        return []

    chunks: list[str] = []
    step = chunk_size - overlap
    start = 0
    while start < len(normalized):
        chunk = normalized[start : start + chunk_size]
        if chunk.strip():
            chunks.append(chunk)
        start += step
    return chunks


def get_embedding(text: str, model: str) -> list[float]:
    response = OLLAMA_CLIENT.embed(model=model, input=text)
    return response["embeddings"][0]


def format_duration(seconds: float) -> str:
    total_seconds = max(0, int(seconds))
    minutes, secs = divmod(total_seconds, 60)
    hours, minutes = divmod(minutes, 60)
    if hours > 0:
        return f"{hours:02d}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def show_progress(label: str, current: int, total: int, start_time: float) -> None:
    elapsed = perf_counter() - start_time
    rate = (current / elapsed) if elapsed > 0 else 0.0
    eta_seconds = ((total - current) / rate) if rate > 0 else 0.0
    eta_text = format_duration(eta_seconds) if current < total and rate > 0 else "00:00"
    percent = (current / total * 100) if total else 100.0
    print(
        f"\r{label}: {current}/{total} ({percent:5.1f}%) | elapsed {format_duration(elapsed)} | ETA {eta_text}",
        end="",
        flush=True,
    )
    if current >= total:
        print()


def collect_chunks(config: IndexConfig) -> tuple[list[ChunkRecord], list[str]]:
    files = [p for p in sorted(config.data_dir.glob("*")) if p.is_file() and p.suffix.lower() in config.supported_suffixes]
    if not files:
        return [], []

    chunks: list[ChunkRecord] = []
    skipped: list[str] = []
    start_time = perf_counter()

    for index, file_path in enumerate(files, start=1):
        content = load_file(file_path)
        if not content.strip():
            skipped.append(file_path.name)
            show_progress("Reading/chunking files", index, len(files), start_time)
            continue

        file_chunks = chunk_text(
            text=content,
            chunk_size=config.chunk_size,
            overlap=config.chunk_overlap,
        )
        for chunk_index, text_chunk in enumerate(file_chunks):
            chunks.append(
                ChunkRecord(
                    source=file_path.name,
                    chunk_index=chunk_index,
                    text=text_chunk,
                )
            )
        show_progress("Reading/chunking files", index, len(files), start_time)

    return chunks, skipped


def index_chunks(collection, chunks: list[ChunkRecord], config: IndexConfig) -> int:
    if not chunks:
        return 0

    errors = 0
    start_time = perf_counter()
    total = len(chunks)

    for index, chunk in enumerate(chunks, start=1):
        try:
            embedding = get_embedding(chunk.text, model=config.embedding_model)
            collection.add(
                ids=[f"doc_{uuid4().hex}"],
                embeddings=[embedding],
                documents=[chunk.text],
                metadatas=[{"source": chunk.source, "chunk_index": chunk.chunk_index}],
            )
        except Exception as exc:
            errors += 1
            print(f"\nError indexing {chunk.source} chunk {chunk.chunk_index}: {exc}")
        finally:
            show_progress("Embedding/saving chunks", index, total, start_time)

    return errors


def main() -> None:
    config = IndexConfig()
    client = chromadb.PersistentClient(path=config.db_dir)
    collection = client.get_or_create_collection(name=config.collection_name)

    existing = collection.count()
    if existing > 0:
        print(f"Collection already contains {existing} chunks.")

    chunks, skipped_files = collect_chunks(config)
    if not chunks:
        print("No supported content found to index.")
        return

    print(f"Prepared {len(chunks)} chunks. Starting embeddings and save...")
    error_count = index_chunks(collection, chunks, config)

    print("\nIndexing complete.")
    print(f"Chunks added: {len(chunks) - error_count}")
    if skipped_files:
        print(f"Skipped empty files: {', '.join(skipped_files)}")
    if error_count:
        print(f"Failed chunks: {error_count}")


if __name__ == "__main__":
    main()
