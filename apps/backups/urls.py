from django.urls import path

from apps.backups import views

app_name = "backups"

urlpatterns = [
    path("", views.backup_list, name="list"),
    path("create/", views.backup_create, name="create"),
    path("<str:filename>/restore/", views.backup_restore, name="restore"),
]
