from __future__ import annotations

import json
from time import perf_counter

from bson.errors import InvalidId
from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.csrf import ensure_csrf_cookie
from pymongo.errors import DuplicateKeyError

from . import mongo_store
from .rag_utils import (
    AVAILABLE_CHAT_MODELS,
    CHAT_MODEL,
    delete_user_thread_data,
    generate_thread_answer,
    index_thread_document,
    resolve_chat_model,
)

SESSION_USER_ID_KEY = "chat_user_id"
MAX_IMAGE_UPLOAD_BYTES = 8 * 1024 * 1024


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


def _iso(value):
    return value.isoformat() if value else None


def _serialize_user(user: dict):
    return {
        "id": mongo_store.serialize_id(user["_id"]),
        "username": user["username"],
        "created_at": _iso(user.get("created_at")),
        "last_login_at": _iso(user.get("last_login_at")),
    }


def _serialize_thread(thread: dict):
    return {
        "id": mongo_store.serialize_id(thread["_id"]),
        "title": thread["title"],
        "created_at": _iso(thread.get("created_at")),
        "updated_at": _iso(thread.get("updated_at")),
        "message_count": thread.get("message_count", 0),
        "document_count": thread.get("document_count", 0),
    }


def _serialize_document(document: dict):
    return {
        "id": mongo_store.serialize_id(document["_id"]),
        "name": document["original_name"],
        "status": document["status"],
        "indexed_chunks": document.get("indexed_chunks", 0),
        "created_at": _iso(document.get("created_at")),
    }


def _serialize_message(message: dict):
    metadata = message.get("metadata") if isinstance(message.get("metadata"), dict) else {}
    return {
        "id": mongo_store.serialize_id(message["_id"]),
        "role": message["role"],
        "content": message["content"],
        "sources": metadata.get("sources", []),
        "attachments": metadata.get("attachments", []),
        "response_time_ms": metadata.get("response_time_ms"),
        "model": metadata.get("model"),
        "requested_model": metadata.get("requested_model"),
        "fallback_from_model": metadata.get("fallback_from_model"),
        "embedding_model": metadata.get("embedding_model"),
        "created_at": _iso(message.get("created_at")),
    }


def _set_session_user(request, user: dict):
    request.session[SESSION_USER_ID_KEY] = mongo_store.serialize_id(user["_id"])
    request.session.modified = True


def _clear_session_user(request):
    request.session.pop(SESSION_USER_ID_KEY, None)
    request.session.modified = True


def _current_user(request):
    user_id = request.session.get(SESSION_USER_ID_KEY)
    if not user_id:
        return None
    try:
        user = mongo_store.get_user_by_id(user_id)
    except InvalidId:
        _clear_session_user(request)
        return None
    if not user:
        _clear_session_user(request)
        return None
    return user


def _require_user(request):
    user = _current_user(request)
    if not user:
        return None, JsonResponse({"success": False, "message": "Authentication required."}, status=401)
    return user, None


def _get_user_thread_or_404(user: dict, thread_id: str):
    try:
        thread = mongo_store.get_thread(user["_id"], thread_id)
    except InvalidId:
        thread = None
    if not thread:
        return None, JsonResponse({"success": False, "message": "Thread not found."}, status=404)
    return thread, None


@ensure_csrf_cookie
def index(request, page_name: str = "chat"):
    current_user = _current_user(request)
    allowed_pages = {"chat", "settings", "models", "profile"}
    current_page = page_name if page_name in allowed_pages else "chat"
    return render(
        request,
        "chatapp/index.html",
        {
            "chat_model": CHAT_MODEL,
            "available_models": AVAILABLE_CHAT_MODELS,
            "current_user": _serialize_user(current_user) if current_user else None,
            "current_page": current_page,
        },
    )


def auth_status_api(request):
    if request.method != "GET":
        return JsonResponse({"success": False, "message": "Method not allowed."}, status=405)

    user = _current_user(request)
    return JsonResponse({"success": True, "authenticated": bool(user), "user": _serialize_user(user) if user else None})


def register_api(request):
    if request.method != "POST":
        return JsonResponse({"success": False, "message": "Method not allowed."}, status=405)

    payload = _json_body(request)
    username = " ".join((payload.get("username") or "").split()).strip()
    password = payload.get("password") or ""

    if len(username) < 3:
        return JsonResponse({"success": False, "message": "Username must be at least 3 characters."}, status=400)
    if len(password) < 6:
        return JsonResponse({"success": False, "message": "Password must be at least 6 characters."}, status=400)

    try:
        user = mongo_store.create_user(username, password)
    except DuplicateKeyError:
        return JsonResponse({"success": False, "message": "Username already exists."}, status=409)

    _set_session_user(request, user)
    mongo_store.log_event(level="info", event_type="auth.register", message="User registered.", user_id=user["_id"])
    return JsonResponse({"success": True, "user": _serialize_user(user)})


def login_api(request):
    if request.method != "POST":
        return JsonResponse({"success": False, "message": "Method not allowed."}, status=405)

    payload = _json_body(request)
    username = payload.get("username") or ""
    password = payload.get("password") or ""
    user = mongo_store.authenticate_user(username, password)

    if not user:
        return JsonResponse({"success": False, "message": "Invalid username or password."}, status=401)

    _set_session_user(request, user)
    mongo_store.log_event(level="info", event_type="auth.login", message="User logged in.", user_id=user["_id"])
    return JsonResponse({"success": True, "user": _serialize_user(user)})


def logout_api(request):
    if request.method != "POST":
        return JsonResponse({"success": False, "message": "Method not allowed."}, status=405)

    user = _current_user(request)
    if user:
        mongo_store.log_event(level="info", event_type="auth.logout", message="User logged out.", user_id=user["_id"])
    _clear_session_user(request)
    return JsonResponse({"success": True})


def threads_api(request):
    user, error_response = _require_user(request)
    if error_response:
        return error_response

    if request.method == "GET":
        threads = mongo_store.list_threads(user["_id"])
        return JsonResponse({"success": True, "threads": [_serialize_thread(item) for item in threads]})

    if request.method == "POST":
        payload = _json_body(request)
        title = _short_title((payload.get("title") or "").strip() or "New chat")
        thread = mongo_store.create_thread(user["_id"], title=title)
        mongo_store.log_event(
            level="info",
            event_type="thread.create",
            message="Thread created.",
            user_id=user["_id"],
            thread_id=thread["_id"],
        )
        thread["message_count"] = 0
        thread["document_count"] = 0
        return JsonResponse({"success": True, "thread": _serialize_thread(thread)})

    if request.method == "DELETE":
        deleted_threads = delete_user_thread_data(user["_id"])
        mongo_store.log_event(
            level="info",
            event_type="thread.delete_all",
            message="All user threads deleted.",
            user_id=user["_id"],
            details={"deleted_threads": deleted_threads},
        )
        return JsonResponse(
            {
                "success": True,
                "deleted_threads": deleted_threads,
                "message": "All threads deleted.",
            }
        )

    return JsonResponse({"success": False, "message": "Method not allowed."}, status=405)


def thread_messages_api(request, thread_id: str):
    user, error_response = _require_user(request)
    if error_response:
        return error_response

    thread, error_response = _get_user_thread_or_404(user, thread_id)
    if error_response:
        return error_response

    if request.method == "GET":
        messages = mongo_store.list_messages(user["_id"], thread["_id"])
        return JsonResponse({"success": True, "messages": [_serialize_message(item) for item in messages]})

    if request.method == "POST":
        payload = request.POST if request.content_type and request.content_type.startswith("multipart/form-data") else _json_body(request)
        selected_model = resolve_chat_model(payload.get("model"))
        user_input = (payload.get("message") or "").strip()
        image_file = request.FILES.get("image")
        image_bytes = None
        attachment_metadata = []

        if image_file:
            content_type = (getattr(image_file, "content_type", "") or "").lower()
            if not content_type.startswith("image/"):
                return JsonResponse({"success": False, "message": "Only image uploads are supported here."}, status=400)
            if image_file.size > MAX_IMAGE_UPLOAD_BYTES:
                return JsonResponse({"success": False, "message": "Image is too large. Keep it under 8 MB."}, status=400)
            if not selected_model.get("supports_images"):
                return JsonResponse(
                    {
                        "success": False,
                        "message": f"{selected_model['name']} does not support image prompts. Pick a vision model.",
                    },
                    status=400,
                )

            image_bytes = image_file.read()
            if not image_bytes:
                return JsonResponse({"success": False, "message": "Uploaded image is empty."}, status=400)

            attachment_metadata.append(
                {
                    "kind": "image",
                    "name": image_file.name,
                    "content_type": content_type or "application/octet-stream",
                    "file_size": len(image_bytes),
                }
            )

        if not user_input and not image_bytes:
            return JsonResponse({"success": False, "message": "Message or image is required."}, status=400)

        effective_prompt = user_input or "Please analyze the attached image."

        user_message = mongo_store.create_message(
            user["_id"],
            thread["_id"],
            role="user",
            content=effective_prompt,
            metadata={
                "requested_model": selected_model["name"],
                "attachments": attachment_metadata,
            },
        )

        if thread["title"] == "New chat":
            mongo_store.update_thread_title(thread["_id"], _short_title(effective_prompt, max_len=56))

        started_at = perf_counter()
        fallback_used = False
        fallback_from_model = None
        try:
            generated = generate_thread_answer(
                user["_id"],
                thread["_id"],
                effective_prompt,
                question_already_in_memory=True,
                chat_model=selected_model["name"],
                image_bytes=image_bytes,
            )
        except Exception as exc:
            fallback_error = None
            can_retry_with_default = not image_bytes and selected_model["name"] != CHAT_MODEL

            if can_retry_with_default:
                try:
                    generated = generate_thread_answer(
                        user["_id"],
                        thread["_id"],
                        effective_prompt,
                        question_already_in_memory=True,
                        chat_model=CHAT_MODEL,
                        image_bytes=None,
                    )
                    fallback_used = True
                    fallback_from_model = selected_model["name"]
                except Exception as retry_exc:
                    fallback_error = retry_exc

            if fallback_used:
                response_time_ms = int((perf_counter() - started_at) * 1000)
                mongo_store.log_event(
                    level="warning",
                    event_type="chat.fallback",
                    message="Primary model failed; default model fallback used.",
                    user_id=user["_id"],
                    thread_id=thread["_id"],
                    details={
                        "question": effective_prompt,
                        "response_time_ms": response_time_ms,
                        "requested_model": selected_model["name"],
                        "fallback_model": generated.get("model") or CHAT_MODEL,
                        "had_image": False,
                        "error": str(exc),
                    },
                )
            else:
                response_time_ms = int((perf_counter() - started_at) * 1000)
                final_error = fallback_error or exc
                error_text = str(final_error).strip() or "Unknown response generation error."
                generated = {
                    "answer": f"I could not generate a response. {error_text}",
                    "sources": [],
                    "model": selected_model["name"],
                    "embedding_model": None,
                    "used_document_context": False,
                }
                mongo_store.log_event(
                    level="error",
                    event_type="chat.error",
                    message="Response generation failed.",
                    user_id=user["_id"],
                    thread_id=thread["_id"],
                    details={
                        "question": effective_prompt,
                        "response_time_ms": response_time_ms,
                        "requested_model": selected_model["name"],
                        "had_image": bool(image_bytes),
                        "error": str(final_error),
                    },
                )
        else:
            response_time_ms = int((perf_counter() - started_at) * 1000)

        assistant_metadata = {
            "sources": generated.get("sources", []),
            "response_time_ms": response_time_ms,
            "model": generated.get("model"),
            "requested_model": selected_model["name"],
            "fallback_from_model": fallback_from_model,
            "embedding_model": generated.get("embedding_model"),
            "used_document_context": generated.get("used_document_context", False),
        }
        assistant_message = mongo_store.create_message(
            user["_id"],
            thread["_id"],
            role="assistant",
            content=generated["answer"],
            metadata=assistant_metadata,
        )

        mongo_store.touch_thread(thread["_id"])
        mongo_store.log_event(
            level="info",
            event_type="chat.exchange",
            message="Chat exchange completed.",
            user_id=user["_id"],
            thread_id=thread["_id"],
            details={
                "question": effective_prompt,
                "answer_preview": generated["answer"][:240],
                "response_time_ms": response_time_ms,
                "requested_model": selected_model["name"],
                "model": generated.get("model"),
                "embedding_model": generated.get("embedding_model"),
                "had_image": bool(image_bytes),
                "source_count": len(generated.get("sources", [])),
            },
        )

        return JsonResponse(
            {
                "success": True,
                "user_message": _serialize_message(user_message),
                "assistant_message": _serialize_message(assistant_message),
            }
        )

    return JsonResponse({"success": False, "message": "Method not allowed."}, status=405)


def thread_documents_api(request, thread_id: str):
    user, error_response = _require_user(request)
    if error_response:
        return error_response

    thread, error_response = _get_user_thread_or_404(user, thread_id)
    if error_response:
        return error_response

    if request.method == "GET":
        documents = mongo_store.list_documents(user["_id"], thread["_id"])
        return JsonResponse({"success": True, "documents": [_serialize_document(item) for item in documents]})

    if request.method == "POST":
        uploaded_file = request.FILES.get("document")
        if not uploaded_file:
            return JsonResponse({"success": False, "message": "No file uploaded."}, status=400)

        file_bytes = uploaded_file.read()
        document = mongo_store.create_document(
            user["_id"],
            thread["_id"],
            uploaded_file.name,
            file_bytes,
            getattr(uploaded_file, "content_type", "application/octet-stream"),
        )

        try:
            result = index_thread_document(document)
        except Exception as exc:
            mongo_store.update_document_status(document["_id"], "failed", 0)
            document["status"] = "failed"
            document["indexed_chunks"] = 0
            result = {"success": False, "message": "Indexing failed. Check model and embedding server."}
            mongo_store.log_event(
                level="error",
                event_type="document.index_error",
                message="Document indexing failed.",
                user_id=user["_id"],
                thread_id=thread["_id"],
                details={"document_name": uploaded_file.name, "error": str(exc)},
            )
        else:
            document["status"] = "ready" if result.get("success") else "failed"
            document["indexed_chunks"] = result.get("chunks", 0) if result.get("success") else 0

        if result.get("success"):
            system_text = f"Attached document: {document['original_name']} ({document['indexed_chunks']} chunks indexed)."
            event_type = "document.indexed"
            level = "info"
        else:
            system_text = f"Document upload failed: {document['original_name']}. {result.get('message', '')}".strip()
            event_type = "document.failed"
            level = "warning"

        system_message = mongo_store.create_message(
            user["_id"],
            thread["_id"],
            role="system",
            content=system_text,
            metadata={
                "event": "document_upload",
                "document_id": mongo_store.serialize_id(document["_id"]),
                "status": document["status"],
            },
        )

        mongo_store.touch_thread(thread["_id"])
        mongo_store.log_event(
            level=level,
            event_type=event_type,
            message="Document processed.",
            user_id=user["_id"],
            thread_id=thread["_id"],
            details={
                "document_name": document["original_name"],
                "status": document["status"],
                "indexed_chunks": document["indexed_chunks"],
                "content_type": document.get("content_type"),
                "file_size": document.get("file_size"),
            },
        )

        return JsonResponse(
            {
                "success": result.get("success", False),
                "message": result.get("message", ""),
                "document": _serialize_document(document),
                "system_message": _serialize_message(system_message),
            }
        )

    return JsonResponse({"success": False, "message": "Method not allowed."}, status=405)
