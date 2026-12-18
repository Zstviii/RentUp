from django.urls import path

from apps.clients import views

app_name = "clients"

urlpatterns = [
    path("", views.client_list, name="list"),
    path("export.csv", views.client_export, name="export"),
    path("new/", views.client_create, name="create"),
    path("<int:client_id>/", views.client_detail, name="detail"),
    path("<int:client_id>/edit/", views.client_update, name="edit"),
    path("<int:client_id>/delete/", views.client_delete, name="delete"),
]
