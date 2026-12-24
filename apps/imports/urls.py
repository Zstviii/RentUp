from django.urls import path

from apps.imports import views

app_name = "imports"

urlpatterns = [
    path("", views.import_upload, name="upload"),
    path("preview/", views.import_preview, name="preview"),
    path("confirm/", views.import_confirm, name="confirm"),
]
