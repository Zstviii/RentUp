from django.contrib import admin

from apps.audit.models import AuditEntry


@admin.register(AuditEntry)
class AuditEntryAdmin(admin.ModelAdmin):
    list_display = ("created_at", "action", "object_label", "result", "actor")
    list_filter = ("action", "object_type", "result", "created_at")
    search_fields = ("object_label", "object_id", "message", "actor__username")
    readonly_fields = (
        "created_at",
        "action",
        "object_type",
        "object_id",
        "object_label",
        "result",
        "message",
        "actor",
        "previous_values",
        "new_values",
    )
