# Local Threaded RAG Chat (Django + Ollama)

This project is a local AI chat app with:
- persistent chat threads
- per-thread document upload (`.txt`, `.pdf`, `.docx`)
- retrieval-augmented generation (RAG) with ChromaDB
- local LLM + embeddings via Ollama

The web app runs on Django and serves a single-page chat UI.

## 1) Prerequisites

Install these first:
- Python 3.10+ (project currently runs with Python 3.13)
- Ollama
- `pip` (comes with Python)

## 2) Project Setup

From the project root (`ai-project`):

### Windows (PowerShell)
```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install django chromadb ollama python-docx pypdf
```

### macOS/Linux
```bash
python3 -m venv venv
source venv/bin/activate
python -m pip install --upgrade pip
pip install django chromadb ollama python-docx pypdf
```

## 3) Start Ollama

Open a separate terminal and start Ollama:

```bash
ollama serve
```

Pull the models used by this app:

```bash
ollama pull embeddinggemma
ollama pull llama3.2:3b
ollama pull qwen2.5:7b
ollama pull mistral:7b
ollama pull llava:7b
```

Verify models are present:

```bash
ollama list
```

Notes:
- Keep `ollama serve` running while using the app.
- If Ollama is running as a background service on your machine, you may not need to run `ollama serve` manually.

## 4) Initialize Django DB

Back in your project terminal (with venv active):

```bash
python manage.py makemigrations
python manage.py migrate
```

## 5) Run the Web App

```bash
python manage.py runserver
```

Open:
- `http://127.0.0.1:8000/`

## 6) How to Use the App

1. Open the app in browser.
2. A new thread is created automatically (or click `+ New Thread`).
3. Pick a model from the composer dropdown.
4. Type a message and send.
5. Attach documents with the `Doc` button in the composer.
6. Attach screenshots or images with the `Image` button when a vision-capable model is selected.
7. Ask questions about uploaded documents; source chunks are shown under assistant messages.

## 7) Important Model Config

Current model constants are in `chatapp/rag_utils.py`:
- embedding model: `embeddinggemma`
- default chat models: `llama3.2:3b`, `qwen2.5:7b`, `mistral:7b`, `llava:7b`

The composer now includes a model dropdown. `llava:7b` is configured as the built-in vision-capable option for image and screenshot prompts.

Optional environment overrides:
- `OLLAMA_CHAT_MODELS=llama3.2:3b,qwen2.5:7b,mistral:7b,llava:7b`
- `OLLAMA_DEFAULT_CHAT_MODEL=llama3.2:3b`

If you change model names there, run `ollama pull <new-model>` first.

## 8) Project Data Folders

Runtime-generated folders/files:
- `db.sqlite3` (Django database)
- `uploads/` (uploaded docs)
- `chroma_db/` (vector database)

## 9) API Routes (Web App)

- `GET/POST /api/threads/`
- `GET/POST /api/threads/<thread_id>/messages/`
- `GET/POST /api/threads/<thread_id>/documents/`

## 10) Troubleshooting

### "I could not generate a response..."
Cause: Ollama not running or model missing.  
Fix:
```bash
ollama serve
ollama pull embeddinggemma
ollama pull llama3.2:3b
```

### Document upload shows indexing failed
Cause: embedding call failed, unsupported file, or empty content.  
Fix:
- check Ollama is running
- use supported file types (`.txt`, `.pdf`, `.docx`)
- ensure file has extractable text (not image-only scan)

### Django import/module errors
Cause: virtual environment not active or dependencies not installed.  
Fix:
- activate venv
- rerun install command:
```bash
pip install django chromadb ollama python-docx pypdf
```

## 11) Optional Legacy Scripts (Non-web)

These are separate from the Django thread UI:
- `index_docs.py`: bulk index docs from `data/` into collection `my_docs`
- `chat_with_docs.py`: terminal chat against `my_docs`
- `app.py`: Tkinter desktop chat UI against `my_docs`

Use only if you also want the older local workflow.
