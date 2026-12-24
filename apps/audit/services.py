from apps.audit.models import AuditEntry
from apps.audit.privacy import redact_sensitive_values


def record_action(
    *,
    action,
    object_type,
    object_id="",
    object_label,
    result=AuditEntry.Result.SUCCESS,
    message="",
    actor=None,
    previous_values=None,
    new_values=None,
):
    if actor is not None and not getattr(actor, "is_authenticated", False):
        actor = None

    return AuditEntry.objects.create(
        action=action,
        object_type=object_type,
        object_id=str(object_id) if object_id else "",
        object_label=object_label,
        result=result,
        message=message,
        actor=actor,
        previous_values=redact_sensitive_values(previous_values or {}),
        new_values=redact_sensitive_values(new_values or {}),
    )


def record_failure(
    *,
    action,
    object_type,
    object_id="",
    object_label,
    actor=None,
    message="",
):
    return record_action(
        action=action,
        object_type=object_type,
        object_id=object_id,
        object_label=object_label,
        result=AuditEntry.Result.FAILURE,
        message=message,
        actor=actor,
    )
