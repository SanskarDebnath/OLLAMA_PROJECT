from __future__ import annotations

from functools import lru_cache
from typing import Any

from bson import ObjectId
from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.utils import timezone
from gridfs import GridFS
from pymongo import ASCENDING, DESCENDING, MongoClient
from pymongo.collection import Collection
from pymongo.database import Database

_INDEXES_READY = False


def utcnow():
    return timezone.now()


@lru_cache(maxsize=1)
def get_client() -> MongoClient:
    return MongoClient(settings.MONGO_URI, serverSelectionTimeoutMS=5000)


@lru_cache(maxsize=1)
def get_database() -> Database:
    database = get_client()[settings.MONGO_DB_NAME]
    ensure_indexes(database)
    return database


@lru_cache(maxsize=1)
def get_fs() -> GridFS:
    return GridFS(get_database())


def ensure_indexes(database: Database):
    global _INDEXES_READY
    if _INDEXES_READY:
        return

    database.users.create_index([("username_lower", ASCENDING)], unique=True)
    database.threads.create_index([("user_id", ASCENDING), ("updated_at", DESCENDING)])
    database.messages.create_index([("thread_id", ASCENDING), ("created_at", ASCENDING)])
    database.documents.create_index([("thread_id", ASCENDING), ("created_at", DESCENDING)])
    database.document_chunks.create_index([("thread_id", ASCENDING), ("document_id", ASCENDING)])
    database.app_logs.create_index([("created_at", DESCENDING)])
    _INDEXES_READY = True


def oid(value: Any) -> ObjectId:
    if isinstance(value, ObjectId):
        return value
    return ObjectId(str(value))


def serialize_id(value: Any) -> str:
    return str(value)


def users_collection() -> Collection:
    return get_database().users


def threads_collection() -> Collection:
    return get_database().threads


def messages_collection() -> Collection:
    return get_database().messages


def documents_collection() -> Collection:
    return get_database().documents


def document_chunks_collection() -> Collection:
    return get_database().document_chunks


def logs_collection() -> Collection:
    return get_database().app_logs


def create_user(username: str, password: str):
    normalized_username = " ".join(username.split()).strip()
    username_lower = normalized_username.lower()
    now = utcnow()
    payload = {
        "username": normalized_username,
        "username_lower": username_lower,
        "password_hash": make_password(password),
        "created_at": now,
        "last_login_at": now,
    }
    result = users_collection().insert_one(payload)
    payload["_id"] = result.inserted_id
    return payload


def get_user_by_id(user_id: str | ObjectId):
    return users_collection().find_one({"_id": oid(user_id)})


def get_user_by_username(username: str):
    return users_collection().find_one({"username_lower": username.strip().lower()})


def authenticate_user(username: str, password: str):
    user = get_user_by_username(username)
    if not user:
        return None
    if not check_password(password, user.get("password_hash", "")):
        return None
    users_collection().update_one({"_id": user["_id"]}, {"$set": {"last_login_at": utcnow()}})
    user["last_login_at"] = utcnow()
    return user


def create_thread(user_id: str | ObjectId, title: str):
    now = utcnow()
    payload = {
        "user_id": oid(user_id),
        "title": title,
        "created_at": now,
        "updated_at": now,
    }
    result = threads_collection().insert_one(payload)
    payload["_id"] = result.inserted_id
    return payload


def get_thread(user_id: str | ObjectId, thread_id: str | ObjectId):
    return threads_collection().find_one({"_id": oid(thread_id), "user_id": oid(user_id)})


def list_threads(user_id: str | ObjectId):
    user_oid = oid(user_id)
    threads = list(threads_collection().find({"user_id": user_oid}).sort("updated_at", DESCENDING))
    for thread in threads:
        thread["message_count"] = messages_collection().count_documents({"thread_id": thread["_id"]})
        thread["document_count"] = documents_collection().count_documents({"thread_id": thread["_id"]})
    return threads


def update_thread_title(thread_id: str | ObjectId, title: str):
    now = utcnow()
    threads_collection().update_one({"_id": oid(thread_id)}, {"$set": {"title": title, "updated_at": now}})


def touch_thread(thread_id: str | ObjectId):
    threads_collection().update_one({"_id": oid(thread_id)}, {"$set": {"updated_at": utcnow()}})


def create_message(
    user_id: str | ObjectId,
    thread_id: str | ObjectId,
    role: str,
    content: str,
    metadata: dict[str, Any] | None = None,
):
    payload = {
        "user_id": oid(user_id),
        "thread_id": oid(thread_id),
        "role": role,
        "content": content,
        "metadata": metadata or {},
        "created_at": utcnow(),
    }
    result = messages_collection().insert_one(payload)
    payload["_id"] = result.inserted_id
    return payload


def list_messages(user_id: str | ObjectId, thread_id: str | ObjectId):
    return list(
        messages_collection()
        .find({"user_id": oid(user_id), "thread_id": oid(thread_id)})
        .sort("created_at", ASCENDING)
    )


def get_recent_messages(user_id: str | ObjectId, thread_id: str | ObjectId, limit: int):
    messages = list(
        messages_collection()
        .find({"user_id": oid(user_id), "thread_id": oid(thread_id)})
        .sort("created_at", DESCENDING)
        .limit(limit)
    )
    messages.reverse()
    return messages


def create_document(
    user_id: str | ObjectId,
    thread_id: str | ObjectId,
    original_name: str,
    file_bytes: bytes,
    content_type: str,
):
    file_id = get_fs().put(
        file_bytes,
        filename=original_name,
        content_type=content_type or "application/octet-stream",
        user_id=str(oid(user_id)),
        thread_id=str(oid(thread_id)),
    )
    now = utcnow()
    payload = {
        "user_id": oid(user_id),
        "thread_id": oid(thread_id),
        "file_id": file_id,
        "original_name": original_name,
        "content_type": content_type or "application/octet-stream",
        "file_size": len(file_bytes),
        "indexed_chunks": 0,
        "status": "pending",
        "created_at": now,
        "updated_at": now,
    }
    result = documents_collection().insert_one(payload)
    payload["_id"] = result.inserted_id
    return payload


def get_document(user_id: str | ObjectId, document_id: str | ObjectId):
    return documents_collection().find_one({"_id": oid(document_id), "user_id": oid(user_id)})


def list_documents(user_id: str | ObjectId, thread_id: str | ObjectId):
    return list(
        documents_collection()
        .find({"user_id": oid(user_id), "thread_id": oid(thread_id)})
        .sort("created_at", DESCENDING)
    )


def update_document_status(document_id: str | ObjectId, status: str, indexed_chunks: int = 0):
    documents_collection().update_one(
        {"_id": oid(document_id)},
        {"$set": {"status": status, "indexed_chunks": indexed_chunks, "updated_at": utcnow()}},
    )


def get_document_bytes(document: dict[str, Any]) -> bytes:
    return get_fs().get(document["file_id"]).read()


def replace_document_chunks(
    user_id: str | ObjectId,
    thread_id: str | ObjectId,
    document_id: str | ObjectId,
    source: str,
    chunks: list[str],
    embeddings: list[list[float]],
):
    document_id = oid(document_id)
    thread_id = oid(thread_id)
    user_id = oid(user_id)
    document_chunks_collection().delete_many({"document_id": document_id})

    if not chunks:
        return

    now = utcnow()
    payload = []
    for chunk_index, (chunk, embedding) in enumerate(zip(chunks, embeddings)):
        payload.append(
            {
                "user_id": user_id,
                "thread_id": thread_id,
                "document_id": document_id,
                "source": source,
                "chunk_index": chunk_index,
                "text": chunk,
                "embedding": embedding,
                "created_at": now,
            }
        )

    document_chunks_collection().insert_many(payload)


def list_thread_chunks(thread_id: str | ObjectId):
    return list(document_chunks_collection().find({"thread_id": oid(thread_id)}))


def delete_threads_for_user(user_id: str | ObjectId):
    user_oid = oid(user_id)
    threads = list(threads_collection().find({"user_id": user_oid}, {"_id": 1}))
    thread_ids = [item["_id"] for item in threads]
    documents = list(documents_collection().find({"user_id": user_oid}, {"file_id": 1}))

    for document in documents:
        try:
            get_fs().delete(document["file_id"])
        except Exception:
            pass

    if thread_ids:
        messages_collection().delete_many({"thread_id": {"$in": thread_ids}})
        documents_collection().delete_many({"thread_id": {"$in": thread_ids}})
        document_chunks_collection().delete_many({"thread_id": {"$in": thread_ids}})
        logs_collection().delete_many({"thread_id": {"$in": thread_ids}, "user_id": user_oid})

    result = threads_collection().delete_many({"user_id": user_oid})
    return result.deleted_count


def log_event(
    *,
    level: str,
    event_type: str,
    message: str,
    details: dict[str, Any] | None = None,
    user_id: str | ObjectId | None = None,
    thread_id: str | ObjectId | None = None,
):
    payload: dict[str, Any] = {
        "level": level,
        "event_type": event_type,
        "message": message,
        "details": details or {},
        "created_at": utcnow(),
    }
    if user_id is not None:
        payload["user_id"] = oid(user_id)
    if thread_id is not None:
        payload["thread_id"] = oid(thread_id)
    logs_collection().insert_one(payload)
