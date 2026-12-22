import hashlib

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.accounts.models import UserProfile
from apps.accounts.permissions import role_required
from apps.audit.models import AuditEntry
from apps.audit.services import record_action
from apps.imports.forms import ImportUploadForm
from apps.imports.services import confirm_import, parse_import_file, validate_rows


SESSION_KEY = "rentup_import_preview"


@require_http_methods(["GET", "POST"])
@role_required(
    UserProfile.Role.ADMINISTRATOR,
    UserProfile.Role.MANAGER,
    UserProfile.Role.EMPLOYEE,
)
def import_upload(request):
    form = ImportUploadForm(
        request.POST if request.method == "POST" else None,
        request.FILES if request.method == "POST" else None,
        initial={"entity": request.GET.get("entity", "vehicle")},
    )
    if request.method == "POST" and form.is_valid():
        upload = form.cleaned_data["file"]
        entity = form.cleaned_data["entity"]
        try:
            columns, rows = parse_import_file(upload)
            valid, rejected, duplicates = validate_rows(entity, rows)
            upload.seek(0)
            file_hash = hashlib.sha256(upload.read()).hexdigest()
        except ValidationError as error:
            messages.error(request, "; ".join(error.messages))
        else:
            request.session[SESSION_KEY] = {
                "entity": entity,
                "filename": upload.name,
                "file_hash": file_hash,
                "columns": columns,
                "rows": rows,
                "valid": valid,
                "rejected": rejected,
                "duplicates": duplicates,
            }
            return redirect("imports:preview")

    return render(request, "imports/upload.html", {"form": form})


@require_GET
@role_required(
    UserProfile.Role.ADMINISTRATOR,
    UserProfile.Role.MANAGER,
    UserProfile.Role.EMPLOYEE,
)
def import_preview(request):
    preview = request.session.get(SESSION_KEY)
    if preview is None:
        result = request.session.get("rentup_import_result")
        if result is None:
            messages.error(request, "Сначала загрузите файл для импорта.")
            return redirect("imports:upload")
        return render(request, "imports/preview.html", {"preview": None, "result": result})
    preview["total"] = len(preview["rows"])
    preview["valid_count"] = len(preview["valid"])
    preview["rejected_count"] = len(preview["rejected"])
    preview["duplicate_count"] = len(preview["duplicates"])
    return render(request, "imports/preview.html", {"preview": preview})


@require_POST
@role_required(
    UserProfile.Role.ADMINISTRATOR,
    UserProfile.Role.MANAGER,
    UserProfile.Role.EMPLOYEE,
)
def import_confirm(request):
    preview = request.session.get(SESSION_KEY)
    if preview is None:
        messages.error(request, "Предварительный просмотр импорта не найден.")
        return redirect("imports:upload")
    submitted_hash = request.POST.get("file_hash", "")
    if submitted_hash != preview["file_hash"]:
        messages.error(request, "Подтверждение не соответствует загруженному файлу.")
        return redirect("imports:preview")

    created, skipped, rejected = confirm_import(
        preview["entity"],
        preview["valid"],
        file_hash=preview["file_hash"],
        actor=request.user,
    )
    record_action(
        action=AuditEntry.Action.DATA_IMPORTED,
        object_type="import",
        object_id=preview["file_hash"][:12],
        object_label=f"Импорт файла {preview['filename']}",
        actor=request.user,
        new_values={
            "entity": preview["entity"],
            "total": len(preview["rows"]),
            "success": len(created),
            "rejected": len(preview["rejected"]) + len(rejected),
            "duplicates": len(preview["duplicates"]) + len(skipped),
        },
    )
    request.session.pop(SESSION_KEY, None)
    request.session["rentup_import_result"] = {
        "filename": preview["filename"],
        "total": len(preview["rows"]),
        "success": len(created),
        "rejected": len(preview["rejected"]) + len(rejected),
        "duplicates": len(preview["duplicates"]) + len(skipped),
        "reasons": preview["rejected"] + rejected,
        "duplicates_reasons": preview["duplicates"] + skipped,
    }
    messages.success(request, "Импорт завершён.")
    return redirect("imports:preview")
