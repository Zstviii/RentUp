from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.accounts.models import UserProfile
from apps.accounts.permissions import role_required
from apps.audit.models import AuditEntry
from apps.audit.services import record_action
from apps.fleet.forms import TariffForm, VehicleArchiveFilterForm, VehicleForm
from apps.fleet.models import Tariff, Vehicle
from apps.fleet.services import (
    create_tariff,
    create_vehicle,
    delete_tariff,
    delete_vehicle,
    bulk_set_tariff_status,
    bulk_set_vehicle_status,
    archive_vehicle as archive_vehicle_service,
    restore_vehicle as restore_vehicle_service,
    update_tariff,
    update_vehicle,
)


def _vehicle_audit_values(vehicle):
    return {
        "registration_number": vehicle.registration_number,
        "vin": vehicle.vin,
        "make": vehicle.make,
        "model": vehicle.model,
        "vehicle_class": vehicle.vehicle_class,
        "tariff_id": vehicle.tariff_id,
        "status": vehicle.status,
    }


def _tariff_audit_values(tariff):
    return {
        "name": tariff.name,
        "vehicle_class": tariff.vehicle_class,
        "daily_rate": str(tariff.daily_rate),
        "hourly_rate": str(tariff.hourly_rate),
        "late_fee_per_hour": str(tariff.late_fee_per_hour),
        "fuel_fee_per_percent": str(tariff.fuel_fee_per_percent),
        "is_active": tariff.is_active,
    }


@require_GET
@role_required(
    UserProfile.Role.ADMINISTRATOR,
    UserProfile.Role.MANAGER,
    UserProfile.Role.EMPLOYEE,
)
def vehicle_list(request):
    vehicles = Vehicle.objects.select_related("tariff").filter(
        status__in=(Vehicle.Status.READY, Vehicle.Status.MAINTENANCE)
    )
    search = request.GET.get("q", "").strip()
    vehicle_class = request.GET.get("vehicle_class", "")
    status = request.GET.get("status", "")
    if search:
        vehicles = vehicles.filter(
            Q(registration_number__icontains=search)
            | Q(vin__icontains=search)
            | Q(make__icontains=search)
            | Q(model__icontains=search)
        )
    if vehicle_class:
        vehicles = vehicles.filter(vehicle_class=vehicle_class)
    if status:
        vehicles = vehicles.filter(status=status)
    return render(
        request,
        "fleet/vehicle_list.html",
        {"vehicles": vehicles.order_by("registration_number")},
    )


@require_GET
@role_required(
    UserProfile.Role.ADMINISTRATOR,
    UserProfile.Role.MANAGER,
)
def vehicle_archive_list(request):
    form = VehicleArchiveFilterForm(request.GET)
    vehicles = Vehicle.objects.select_related("tariff").filter(
        status=Vehicle.Status.ARCHIVED
    )
    if form.is_valid():
        filters = form.cleaned_data
        if filters["q"]:
            query = filters["q"].strip()
            vehicles = vehicles.filter(
                Q(registration_number__icontains=query)
                | Q(vin__icontains=query)
                | Q(make__icontains=query)
                | Q(model__icontains=query)
            )
        if filters["vehicle_class"]:
            vehicles = vehicles.filter(vehicle_class=filters["vehicle_class"])
        if filters["archived_from"] or filters["archived_to"]:
            vehicles = vehicles.filter(archived_at_is_unknown=False)
        if filters["archived_from"]:
            vehicles = vehicles.filter(
                archived_at__date__gte=filters["archived_from"]
            )
        if filters["archived_to"]:
            vehicles = vehicles.filter(
                archived_at__date__lte=filters["archived_to"]
            )
    else:
        vehicles = vehicles.none()
    return render(
        request,
        "fleet/vehicle_archive_list.html",
        {
            "form": form,
            "vehicles": vehicles.order_by("-archived_at", "registration_number"),
        },
    )


@require_http_methods(["GET", "POST"])
@role_required(
    UserProfile.Role.ADMINISTRATOR,
    UserProfile.Role.MANAGER,
)
def vehicle_archive(request, vehicle_id):
    vehicle = get_object_or_404(
        Vehicle.objects.select_related("tariff").filter(
            status__in=(Vehicle.Status.READY, Vehicle.Status.MAINTENANCE)
        ),
        pk=vehicle_id,
    )
    if request.method == "POST":
        try:
            archive_vehicle_service(
                vehicle_id=vehicle.pk,
                actor=request.user,
            )
        except (ValidationError, ValueError, IntegrityError) as error:
            reason = "; ".join(error.messages) if hasattr(error, "messages") else str(error)
            messages.error(request, reason)
            return redirect("fleet:detail", vehicle_id=vehicle.pk)
        messages.success(
            request,
            f"Автомобиль {vehicle.registration_number} помещён в архив.",
        )
        return redirect("fleet:archive")
    return render(
        request,
        "fleet/vehicle_archive_confirm.html",
        {"vehicle": vehicle, "action": "archive"},
    )


@require_http_methods(["GET", "POST"])
@role_required(
    UserProfile.Role.ADMINISTRATOR,
    UserProfile.Role.MANAGER,
)
def vehicle_restore(request, vehicle_id):
    vehicle = get_object_or_404(
        Vehicle.objects.select_related("tariff").filter(
            status=Vehicle.Status.ARCHIVED
        ),
        pk=vehicle_id,
    )
    if request.method == "POST":
        try:
            restore_vehicle_service(
                vehicle_id=vehicle.pk,
                actor=request.user,
            )
        except (ValidationError, ValueError, IntegrityError) as error:
            reason = "; ".join(error.messages) if hasattr(error, "messages") else str(error)
            messages.error(request, reason)
            return redirect("fleet:archive")
        messages.success(
            request,
            f"Автомобиль {vehicle.registration_number} восстановлен.",
        )
        return redirect("fleet:list")
    return render(
        request,
        "fleet/vehicle_archive_confirm.html",
        {"vehicle": vehicle, "action": "restore"},
    )


@require_http_methods(["GET", "POST"])
@role_required(
    UserProfile.Role.ADMINISTRATOR,
    UserProfile.Role.MANAGER,
    UserProfile.Role.EMPLOYEE,
)
def vehicle_create(request):
    form = VehicleForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        try:
            with transaction.atomic():
                vehicle = create_vehicle(
                    registration_number=data["registration_number"],
                    vin=data["vin"],
                    make=data["make"],
                    model=data["model"],
                    vehicle_class=data["vehicle_class"],
                    tariff_id=data["tariff"].pk,
                    mileage=data["mileage"],
                    fuel_level=data["fuel_level"],
                    status=data["status"],
                )
                record_action(
                    action=AuditEntry.Action.VEHICLE_CREATED,
                    object_type="vehicle",
                    object_id=vehicle.pk,
                    object_label=str(vehicle),
                    actor=request.user,
                    new_values=_vehicle_audit_values(vehicle),
                )
        except (ValidationError, ValueError, IntegrityError) as error:
            messages.error(request, "; ".join(error.messages) if hasattr(error, "messages") else str(error))
        else:
            messages.success(request, "Автомобиль добавлен.")
            return redirect("fleet:detail", vehicle_id=vehicle.pk)
    return render(request, "fleet/vehicle_form.html", {"form": form, "creating": True})


@require_http_methods(["GET", "POST"])
@role_required(
    UserProfile.Role.ADMINISTRATOR,
    UserProfile.Role.MANAGER,
    UserProfile.Role.EMPLOYEE,
)
def vehicle_detail(request, vehicle_id):
    vehicle = get_object_or_404(
        Vehicle.objects.select_related("tariff").exclude(
            status=Vehicle.Status.ARCHIVED
        ),
        pk=vehicle_id,
    )
    form = None
    if request.method == "POST":
        form = VehicleForm(request.POST, instance=vehicle)
        if form.is_valid():
            data = form.cleaned_data
            try:
                with transaction.atomic():
                    locked_vehicle = Vehicle.objects.select_for_update().get(
                        pk=vehicle.pk
                    )
                    previous_values = _vehicle_audit_values(locked_vehicle)
                    updated_vehicle = update_vehicle(
                        vehicle_id=vehicle.pk,
                        registration_number=data["registration_number"],
                        vin=data["vin"],
                        make=data["make"],
                        model=data["model"],
                        vehicle_class=data["vehicle_class"],
                        tariff_id=data["tariff"].pk,
                        mileage=data["mileage"],
                        fuel_level=data["fuel_level"],
                        status=data["status"],
                    )
                    record_action(
                        action=AuditEntry.Action.VEHICLE_UPDATED,
                        object_type="vehicle",
                        object_id=updated_vehicle.pk,
                        object_label=str(updated_vehicle),
                        actor=request.user,
                        previous_values=previous_values,
                        new_values=_vehicle_audit_values(updated_vehicle),
                    )
            except (ValidationError, ValueError, IntegrityError) as error:
                messages.error(request, "; ".join(error.messages) if hasattr(error, "messages") else str(error))
            else:
                messages.success(request, "Данные автомобиля обновлены.")
                return redirect("fleet:detail", vehicle_id=vehicle.pk)
    if form is None:
        form = VehicleForm(instance=vehicle)
    return render(
        request,
        "fleet/vehicle_form.html",
        {"form": form, "vehicle": vehicle, "creating": False},
    )


@require_POST
@role_required(
    UserProfile.Role.ADMINISTRATOR,
    UserProfile.Role.MANAGER,
    UserProfile.Role.EMPLOYEE,
)
def vehicle_delete(request, vehicle_id):
    vehicle = get_object_or_404(
        Vehicle.objects.exclude(status=Vehicle.Status.ARCHIVED),
        pk=vehicle_id,
    )
    try:
        with transaction.atomic():
            locked_vehicle = Vehicle.objects.select_for_update().get(pk=vehicle.pk)
            previous_values = _vehicle_audit_values(locked_vehicle)
            delete_vehicle(vehicle_id=vehicle.pk)
            record_action(
                action=AuditEntry.Action.VEHICLE_DELETED,
                object_type="vehicle",
                object_id=vehicle.pk,
                object_label=str(vehicle),
                actor=request.user,
                previous_values=previous_values,
            )
    except (ValidationError, IntegrityError) as error:
        messages.error(request, "; ".join(error.messages) if hasattr(error, "messages") else str(error))
    else:
        messages.success(request, "Автомобиль удалён.")
        return redirect("fleet:list")
    return redirect("fleet:detail", vehicle_id=vehicle.pk)


@require_GET
@role_required(
    UserProfile.Role.ADMINISTRATOR,
    UserProfile.Role.MANAGER,
    UserProfile.Role.EMPLOYEE,
)
def tariff_list(request):
    tariffs = Tariff.objects.all().order_by("vehicle_class", "name")
    return render(request, "fleet/tariff_list.html", {"tariffs": tariffs})


@require_http_methods(["GET", "POST"])
@role_required(
    UserProfile.Role.ADMINISTRATOR,
    UserProfile.Role.MANAGER,
    UserProfile.Role.EMPLOYEE,
)
def tariff_create(request):
    form = TariffForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        try:
            with transaction.atomic():
                tariff = create_tariff(
                    name=data["name"],
                    vehicle_class=data["vehicle_class"],
                    daily_rate=data["daily_rate"],
                    hourly_rate=data["hourly_rate"],
                    late_fee_per_hour=data["late_fee_per_hour"],
                    fuel_fee_per_percent=data["fuel_fee_per_percent"],
                )
                tariff.is_active = data["is_active"]
                tariff.save(update_fields=("is_active",))
                record_action(
                    action=AuditEntry.Action.TARIFF_CREATED,
                    object_type="tariff",
                    object_id=tariff.pk,
                    object_label=tariff.name,
                    actor=request.user,
                    new_values=_tariff_audit_values(tariff),
                )
        except (ValidationError, ValueError, IntegrityError) as error:
            messages.error(request, "; ".join(error.messages) if hasattr(error, "messages") else str(error))
        else:
            messages.success(request, "Тариф создан.")
            return redirect("fleet:tariff_detail", tariff_id=tariff.pk)
    return render(request, "fleet/tariff_form.html", {"form": form, "creating": True})


@require_http_methods(["GET", "POST"])
@role_required(
    UserProfile.Role.ADMINISTRATOR,
    UserProfile.Role.MANAGER,
    UserProfile.Role.EMPLOYEE,
)
def tariff_detail(request, tariff_id):
    tariff = get_object_or_404(Tariff, pk=tariff_id)
    form = TariffForm(request.POST or None, instance=tariff)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        try:
            with transaction.atomic():
                locked_tariff = Tariff.objects.select_for_update().get(pk=tariff.pk)
                previous_values = _tariff_audit_values(locked_tariff)
                updated_tariff = update_tariff(
                    tariff_id=tariff.pk,
                    name=data["name"],
                    vehicle_class=data["vehicle_class"],
                    daily_rate=data["daily_rate"],
                    hourly_rate=data["hourly_rate"],
                    late_fee_per_hour=data["late_fee_per_hour"],
                    fuel_fee_per_percent=data["fuel_fee_per_percent"],
                    is_active=data["is_active"],
                )
                record_action(
                    action=AuditEntry.Action.TARIFF_UPDATED,
                    object_type="tariff",
                    object_id=updated_tariff.pk,
                    object_label=updated_tariff.name,
                    actor=request.user,
                    previous_values=previous_values,
                    new_values=_tariff_audit_values(updated_tariff),
                )
        except (ValidationError, ValueError, IntegrityError) as error:
            messages.error(request, "; ".join(error.messages) if hasattr(error, "messages") else str(error))
        else:
            messages.success(request, "Тариф обновлён.")
            return redirect("fleet:tariff_detail", tariff_id=tariff.pk)
    return render(
        request,
        "fleet/tariff_form.html",
        {"form": form, "tariff": tariff, "creating": False},
    )


@require_POST
@role_required(
    UserProfile.Role.ADMINISTRATOR,
    UserProfile.Role.MANAGER,
    UserProfile.Role.EMPLOYEE,
)
def tariff_delete(request, tariff_id):
    tariff = get_object_or_404(Tariff, pk=tariff_id)
    try:
        with transaction.atomic():
            locked_tariff = Tariff.objects.select_for_update().get(pk=tariff.pk)
            previous_values = _tariff_audit_values(locked_tariff)
            delete_tariff(tariff_id=tariff.pk)
            record_action(
                action=AuditEntry.Action.TARIFF_DELETED,
                object_type="tariff",
                object_id=tariff.pk,
                object_label=tariff.name,
                actor=request.user,
                previous_values=previous_values,
            )
    except (ValidationError, ValueError, IntegrityError) as error:
        messages.error(request, "; ".join(error.messages) if hasattr(error, "messages") else str(error))
    else:
        messages.success(request, "Тариф удалён.")
        return redirect("fleet:tariff_list")
    return redirect("fleet:tariff_detail", tariff_id=tariff.pk)


def _bulk_ids(request, field_name):
    values = request.POST.getlist(field_name)
    if any(not value.strip().isdigit() for value in values):
        raise ValueError("Список объектов содержит некорректный идентификатор.")
    return [int(value) for value in values]


def _record_bulk_failure(request, *, action, object_type, object_label, reason, values=None):
    record_action(
        action=action,
        object_type=object_type,
        object_label=object_label,
        result=AuditEntry.Result.FAILURE,
        message=reason,
        actor=request.user,
        new_values=values or {},
    )


@require_POST
@role_required(
    UserProfile.Role.ADMINISTRATOR,
    UserProfile.Role.MANAGER,
    UserProfile.Role.EMPLOYEE,
)
def bulk_vehicle_status(request):
    action = AuditEntry.Action.BULK_VEHICLE_STATUS
    object_label = "Массовое изменение состояния автомобилей"
    try:
        vehicle_ids = _bulk_ids(request, "vehicle_ids")
    except ValueError as error:
        _record_bulk_failure(
            request,
            action=action,
            object_type="vehicle",
            object_label=object_label,
            reason=str(error),
        )
        messages.error(request, str(error))
        return redirect("fleet:list")

    status = request.POST.get("status", "")
    confirmed = request.POST.get("confirmed") == "yes"
    if not confirmed:
        reason = "Подтвердите выполнение массовой операции."
        _record_bulk_failure(
            request,
            action=action,
            object_type="vehicle",
            object_label=object_label,
            reason=reason,
            values={"vehicle_status": status, "selected": len(vehicle_ids)},
        )
        messages.error(request, reason)
        return redirect("fleet:list")
    try:
        success, rejected = bulk_set_vehicle_status(
            vehicle_ids=vehicle_ids,
            status=status,
        )
    except (ValueError, ValidationError) as error:
        reason = "; ".join(error.messages) if hasattr(error, "messages") else str(error)
        _record_bulk_failure(
            request,
            action=action,
            object_type="vehicle",
            object_label=object_label,
            reason=reason,
            values={"vehicle_status": status, "selected": len(vehicle_ids)},
        )
        messages.error(request, reason)
        return redirect("fleet:list")

    record_action(
        action=action,
        object_type="vehicle",
        object_label=object_label,
        result=(
            AuditEntry.Result.FAILURE
            if rejected
            else AuditEntry.Result.SUCCESS
        ),
        message=f"Отклонено объектов: {len(rejected)}." if rejected else "",
        actor=request.user,
        new_values={
            "vehicle_status": status,
            "selected": len(vehicle_ids),
            "success": [item["id"] for item in success],
            "rejected": [
                {"id": item["id"], "reason": item["reason"]}
                for item in rejected
            ],
        },
    )
    return render(
        request,
        "fleet/bulk_result.html",
        {
            "operation": "Изменение состояния автомобилей",
            "selected_count": len(vehicle_ids),
            "success": success,
            "rejected": rejected,
        },
    )


@require_POST
@role_required(
    UserProfile.Role.ADMINISTRATOR,
    UserProfile.Role.MANAGER,
    UserProfile.Role.EMPLOYEE,
)
def bulk_tariff_status(request):
    action = AuditEntry.Action.BULK_TARIFF_STATUS
    object_label = "Массовое изменение активности тарифов"
    try:
        tariff_ids = _bulk_ids(request, "tariff_ids")
    except ValueError as error:
        _record_bulk_failure(
            request,
            action=action,
            object_type="tariff",
            object_label=object_label,
            reason=str(error),
        )
        messages.error(request, str(error))
        return redirect("fleet:tariff_list")

    raw_is_active = request.POST.get("is_active", "").strip().casefold()
    if raw_is_active not in ("true", "false"):
        reason = "Выберите допустимое значение активности тарифа: true или false."
        _record_bulk_failure(
            request,
            action=action,
            object_type="tariff",
            object_label=object_label,
            reason=reason,
            values={
                "tariff_is_active": request.POST.get("is_active", ""),
                "selected": len(tariff_ids),
            },
        )
        messages.error(request, reason)
        return redirect("fleet:tariff_list")
    is_active = raw_is_active == "true"
    confirmed = request.POST.get("confirmed") == "yes"
    if not confirmed:
        reason = "Подтвердите выполнение массовой операции."
        _record_bulk_failure(
            request,
            action=action,
            object_type="tariff",
            object_label=object_label,
            reason=reason,
            values={"tariff_is_active": is_active, "selected": len(tariff_ids)},
        )
        messages.error(request, reason)
        return redirect("fleet:tariff_list")
    try:
        success, rejected = bulk_set_tariff_status(
            tariff_ids=tariff_ids,
            is_active=is_active,
        )
    except (ValueError, ValidationError) as error:
        reason = "; ".join(error.messages) if hasattr(error, "messages") else str(error)
        _record_bulk_failure(
            request,
            action=action,
            object_type="tariff",
            object_label=object_label,
            reason=reason,
            values={"tariff_is_active": is_active, "selected": len(tariff_ids)},
        )
        messages.error(request, reason)
        return redirect("fleet:tariff_list")

    record_action(
        action=action,
        object_type="tariff",
        object_label=object_label,
        result=(
            AuditEntry.Result.FAILURE
            if rejected
            else AuditEntry.Result.SUCCESS
        ),
        message=f"Отклонено объектов: {len(rejected)}." if rejected else "",
        actor=request.user,
        new_values={
            "tariff_is_active": is_active,
            "selected": len(tariff_ids),
            "success": [item["id"] for item in success],
            "rejected": [
                {"id": item["id"], "reason": item["reason"]}
                for item in rejected
            ],
        },
    )
    return render(
        request,
        "fleet/bulk_result.html",
        {
            "operation": "Изменение активности тарифов",
            "selected_count": len(tariff_ids),
            "success": success,
            "rejected": rejected,
        },
    )
