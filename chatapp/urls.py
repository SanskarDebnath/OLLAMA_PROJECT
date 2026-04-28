from django.urls import path
from . import views

urlpatterns = [
    path("", views.index, name="index"),
    path("settings/", views.index, {"page_name": "settings"}, name="settings_page"),
    path("models/", views.index, {"page_name": "models"}, name="models_page"),
    path("profile/", views.index, {"page_name": "profile"}, name="profile_page"),
    path("api/auth/status/", views.auth_status_api, name="auth_status_api"),
    path("api/auth/register/", views.register_api, name="register_api"),
    path("api/auth/login/", views.login_api, name="login_api"),
    path("api/auth/logout/", views.logout_api, name="logout_api"),
    path("api/threads/", views.threads_api, name="threads_api"),
    path("api/threads/<str:thread_id>/messages/", views.thread_messages_api, name="thread_messages_api"),
    path("api/threads/<str:thread_id>/documents/", views.thread_documents_api, name="thread_documents_api"),
]
