from django.contrib import admin
from django.urls import include, path

from config.views import dashboard

urlpatterns = [
    path("", dashboard, name="home"),
    path("admin/", admin.site.urls),
    path("accounts/", include("apps.accounts.urls")),
    path("notifications/", include("apps.notifications.urls")),
    path("contracts/", include("apps.contracts.urls")),
    path("fleet/", include("apps.fleet.urls")),
    path("activity/", include("apps.audit.urls")),
    path("analytics/", include("apps.analytics.urls")),
    path("imports/", include("apps.imports.urls")),
    path("backups/", include("apps.backups.urls")),
]
