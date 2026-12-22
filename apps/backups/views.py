from django.contrib import messages
from django.core.exceptions import ValidationError
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.accounts.models import UserProfile
from apps.accounts.permissions import role_required
from apps.audit.models import AuditEntry
from apps.audit.services import record_action
from apps.backups.services import (
    create_backup,
    list_backups,
    restore_backup,
    validate_backup,
)


@require_GET
@role_required(UserProfile.Role.ADMINISTRATOR)
def backup_list(request):
    return render(
        request,
        "backups/list.html",
        {"backups": list_backups()},
    )


@require_POST
@role_required(UserProfile.Role.ADMINISTRATOR)
def backup_create(request):
    try:
        path, manifest = create_backup()
    except ValidationError as error:
        messages.error(request, "; ".join(error.messages))
        record_action(
            action=AuditEntry.Action.BACKUP_CREATED,
            object_type="backup",
            object_label="Создание резервной копии",
            result=AuditEntry.Result.FAILURE,
            actor=request.user,
            message="; ".join(error.messages),
        )
    else:
        messages.success(request, f"Резервная копия создана: {path.name}")
        record_action(
            action=AuditEntry.Action.BACKUP_CREATED,
            object_type="backup",
            object_id=path.name,
            object_label=f"Резервная копия {path.name}",
            actor=request.user,
            new_values={
                "size": manifest["size"],
                "sha256": manifest["sha256"],
            },
        )
    return redirect("backups:list")


@require_http_methods(["GET", "POST"])
@role_required(UserProfile.Role.ADMINISTRATOR)
def backup_restore(request, filename):
    if request.method == "POST":
        if request.POST.get("confirmed") != "yes":
            messages.error(request, "Для восстановления требуется подтверждение.")
            return redirect("backups:list")
        try:
            pre_restore = restore_backup(filename, confirmed=True)
        except ValidationError as error:
            messages.error(request, "; ".join(error.messages))
            record_action(
                action=AuditEntry.Action.BACKUP_RESTORED,
                object_type="backup",
                object_id=filename,
                object_label=f"Восстановление резервной копии {filename}",
                result=AuditEntry.Result.FAILURE,
                actor=request.user,
                message="; ".join(error.messages),
            )
        else:
            messages.success(
                request,
                f"Восстановление завершено. Дополнительная копия: {pre_restore.name}",
            )
            record_action(
                action=AuditEntry.Action.BACKUP_RESTORED,
                object_type="backup",
                object_id=filename,
                object_label=f"Восстановление резервной копии {filename}",
                actor=request.user,
                new_values={"pre_restore": pre_restore.name},
            )
        return redirect("backups:list")
    try:
        validate_backup(filename)
    except ValidationError as error:
        messages.error(request, "; ".join(error.messages))
        return redirect("backups:list")
    return render(request, "backups/restore.html", {"filename": filename})
