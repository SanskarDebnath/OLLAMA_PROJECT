from django.urls import path
from . import views

urlpatterns = [
    path("", views.index, name="index"),
    path("api/threads/", views.threads_api, name="threads_api"),
    path("api/threads/<int:thread_id>/messages/", views.thread_messages_api, name="thread_messages_api"),
    path("api/threads/<int:thread_id>/documents/", views.thread_documents_api, name="thread_documents_api"),
]
