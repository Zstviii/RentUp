from django.urls import path

from apps.fleet import views

app_name = "fleet"

urlpatterns = [
    path("", views.vehicle_list, name="list"),
    path("bulk/vehicles/", views.bulk_vehicle_status, name="bulk_vehicle_status"),
    path("bulk/tariffs/", views.bulk_tariff_status, name="bulk_tariff_status"),
    path("tariffs/", views.tariff_list, name="tariff_list"),
    path("tariffs/new/", views.tariff_create, name="tariff_create"),
    path("tariffs/<int:tariff_id>/", views.tariff_detail, name="tariff_detail"),
    path("tariffs/<int:tariff_id>/delete/", views.tariff_delete, name="tariff_delete"),
    path("new/", views.vehicle_create, name="create"),
    path("<int:vehicle_id>/", views.vehicle_detail, name="detail"),
    path("<int:vehicle_id>/delete/", views.vehicle_delete, name="delete"),
]
