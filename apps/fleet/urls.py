from django.urls import path

from apps.fleet import views

app_name = "fleet"

urlpatterns = [
    path("", views.vehicle_list, name="list"),
    path("new/", views.vehicle_create, name="create"),
    path("<int:vehicle_id>/", views.vehicle_detail, name="detail"),
    path("<int:vehicle_id>/delete/", views.vehicle_delete, name="delete"),
]
