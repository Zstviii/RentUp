from django.urls import path

from apps.contracts import views

app_name = "contracts"

urlpatterns = [
    path("", views.contract_list, name="list"),
    path("export.csv", views.contract_export, name="export"),
    path("available-vehicles/", views.vehicle_availability, name="available_vehicles"),
    path("new/", views.contract_create, name="create"),
    path("<int:contract_id>/", views.contract_detail, name="detail"),
]
