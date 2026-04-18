import json

from django.http import JsonResponse
from django.shortcuts import get_object_or_404, render
from django.views.decorators.csrf import ensure_csrf_cookie

from .models import ChatMessage, ChatThread, ThreadDocument
from .rag_utils import delete_thread_vectors, generate_thread_answer, index_thread_document


def _json_body(request):
    try:
        return json.loads(request.body.decode("utf-8") or "{}")
    except (json.JSONDecodeError, UnicodeDecodeError):
        return {}


def _short_title(text: str, max_len: int = 72):
    text = " ".join(text.split())
    if len(text) <= max_len:
        return text
    return f"{text[:max_len - 1]}..."


def _serialize_thread(thread: ChatThread):
    return {
        "id": thread.id,
        "title": thread.title,
        "created_at": thread.created_at.isoformat(),
        "updated_at": thread.updated_at.isoformat(),
        "message_count": thread.messages.count(),
        "document_count": thread.documents.count(),
    }


def _serialize_document(document: ThreadDocument):
    return {
        "id": document.id,
        "name": document.original_name,
        "status": document.status,
        "indexed_chunks": document.indexed_chunks,
        "created_at": document.created_at.isoformat(),
    }


def _serialize_message(message: ChatMessage):
    metadata = message.metadata if isinstance(message.metadata, dict) else {}
    return {
        "id": message.id,
        "role": message.role,
        "content": message.content,
        "sources": metadata.get("sources", []),
        "created_at": message.created_at.isoformat(),
    }


@ensure_csrf_cookie
def index(request):
    return render(request, "chatapp/index.html")


def threads_api(request):
    if request.method == "GET":
        threads = ChatThread.objects.all()
        return JsonResponse({"success": True, "threads": [_serialize_thread(item) for item in threads]})

    if request.method == "POST":
        payload = _json_body(request)
        title = _short_title((payload.get("title") or "").strip() or "New chat")
        thread = ChatThread.objects.create(title=title)
        return JsonResponse({"success": True, "thread": _serialize_thread(thread)})

    if request.method == "DELETE":
        thread_ids = list(ChatThread.objects.values_list("id", flat=True))
        vector_delete_failures = delete_thread_vectors(thread_ids)
        deleted_threads = len(thread_ids)
        ChatThread.objects.all().delete()

        message = "All threads deleted."
        if vector_delete_failures:
            message = f"All threads deleted. Vector cleanup failed for {vector_delete_failures} thread(s)."

        return JsonResponse(
            {
                "success": True,
                "deleted_threads": deleted_threads,
                "message": message,
            }
        )

    return JsonResponse({"success": False, "message": "Method not allowed."}, status=405)


def thread_messages_api(request, thread_id: int):
    thread = get_object_or_404(ChatThread, id=thread_id)

    if request.method == "GET":
        messages = thread.messages.all()
        return JsonResponse({"success": True, "messages": [_serialize_message(item) for item in messages]})

    if request.method == "POST":
        payload = _json_body(request)
        user_input = (payload.get("message") or "").strip()

        if not user_input:
            return JsonResponse({"success": False, "message": "Message is required."}, status=400)

        user_message = ChatMessage.objects.create(
            thread=thread,
            role=ChatMessage.ROLE_USER,
            content=user_input,
        )

        if thread.title == "New chat":
            thread.title = _short_title(user_input, max_len=56)
            thread.save(update_fields=["title"])

        try:
            generated = generate_thread_answer(thread, user_input)
        except Exception:
            generated = {
                "answer": "I could not generate a response. Ensure your local model server is running.",
                "sources": [],
            }

        assistant_message = ChatMessage.objects.create(
            thread=thread,
            role=ChatMessage.ROLE_ASSISTANT,
            content=generated["answer"],
            metadata={"sources": generated.get("sources", [])},
        )

        thread.touch()

        return JsonResponse(
            {
                "success": True,
                "user_message": _serialize_message(user_message),
                "assistant_message": _serialize_message(assistant_message),
            }
        )

    return JsonResponse({"success": False, "message": "Method not allowed."}, status=405)


def thread_documents_api(request, thread_id: int):
    thread = get_object_or_404(ChatThread, id=thread_id)

    if request.method == "GET":
        documents = thread.documents.all()
        return JsonResponse({"success": True, "documents": [_serialize_document(item) for item in documents]})

    if request.method == "POST":
        uploaded_file = request.FILES.get("document")
        if not uploaded_file:
            return JsonResponse({"success": False, "message": "No file uploaded."}, status=400)

        document = ThreadDocument.objects.create(
            thread=thread,
            file=uploaded_file,
            original_name=uploaded_file.name,
        )

        try:
            result = index_thread_document(document)
        except Exception:
            document.status = ThreadDocument.STATUS_FAILED
            document.indexed_chunks = 0
            document.save(update_fields=["status", "indexed_chunks"])
            result = {"success": False, "message": "Indexing failed. Check model and embedding server."}

        if result.get("success"):
            system_text = f"Attached document: {document.original_name} ({document.indexed_chunks} chunks indexed)."
        else:
            system_text = f"Document upload failed: {document.original_name}. {result.get('message', '')}".strip()

        system_message = ChatMessage.objects.create(
            thread=thread,
            role=ChatMessage.ROLE_SYSTEM,
            content=system_text,
            metadata={
                "event": "document_upload",
                "document_id": document.id,
                "status": document.status,
            },
        )

        thread.touch()
        return JsonResponse(
            {
                "success": result.get("success", False),
                "message": result.get("message", ""),
                "document": _serialize_document(document),
                "system_message": _serialize_message(system_message),
            }
        )

    return JsonResponse({"success": False, "message": "Method not allowed."}, status=405)
