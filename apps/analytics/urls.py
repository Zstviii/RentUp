from django.urls import path

from apps.analytics import views

app_name = "analytics"

urlpatterns = [
    path("", views.analytics_dashboard, name="dashboard"),
    path("export.csv", views.analytics_export, name="export"),
]
