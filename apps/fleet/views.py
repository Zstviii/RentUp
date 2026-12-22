from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.accounts.models import UserProfile
from apps.accounts.permissions import role_required
from apps.audit.models import AuditEntry
from apps.audit.services import record_action
from apps.fleet.forms import TariffForm, VehicleForm
from apps.fleet.models import Tariff, Vehicle
from apps.fleet.services import (
    create_tariff,
    create_vehicle,
    delete_tariff,
    delete_vehicle,
    bulk_set_tariff_status,
    bulk_set_vehicle_status,
    update_tariff,
    update_vehicle,
)


@require_GET
@role_required(
    UserProfile.Role.ADMINISTRATOR,
    UserProfile.Role.MANAGER,
    UserProfile.Role.EMPLOYEE,
)
def vehicle_list(request):
    vehicles = Vehicle.objects.select_related("tariff").all()
    search = request.GET.get("q", "").strip()
    vehicle_class = request.GET.get("vehicle_class", "")
    status = request.GET.get("status", "")
    if search:
        vehicles = vehicles.filter(
            registration_number__icontains=search
        ) | vehicles.filter(vin__icontains=search) | vehicles.filter(
            make__icontains=search
        ) | vehicles.filter(model__icontains=search)
    if vehicle_class:
        vehicles = vehicles.filter(vehicle_class=vehicle_class)
    if status:
        vehicles = vehicles.filter(status=status)
    return render(
        request,
        "fleet/vehicle_list.html",
        {"vehicles": vehicles.order_by("registration_number")},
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
    vehicle = get_object_or_404(Vehicle.objects.select_related("tariff"), pk=vehicle_id)
    form = None
    if request.method == "POST":
        form = VehicleForm(request.POST, instance=vehicle)
        if form.is_valid():
            data = form.cleaned_data
            try:
                update_vehicle(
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
    vehicle = get_object_or_404(Vehicle, pk=vehicle_id)
    try:
        delete_vehicle(vehicle_id=vehicle.pk)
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
            tariff = create_tariff(
                name=data["name"],
                vehicle_class=data["vehicle_class"],
                daily_rate=data["daily_rate"],
                hourly_rate=data["hourly_rate"],
                late_fee_per_hour=data["late_fee_per_hour"],
                fuel_fee_per_percent=data["fuel_fee_per_percent"],
            )
        except (ValidationError, ValueError, IntegrityError) as error:
            messages.error(request, "; ".join(error.messages) if hasattr(error, "messages") else str(error))
        else:
            tariff.is_active = data["is_active"]
            tariff.save(update_fields=("is_active",))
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
            update_tariff(
                tariff_id=tariff.pk,
                name=data["name"],
                vehicle_class=data["vehicle_class"],
                daily_rate=data["daily_rate"],
                hourly_rate=data["hourly_rate"],
                late_fee_per_hour=data["late_fee_per_hour"],
                fuel_fee_per_percent=data["fuel_fee_per_percent"],
                is_active=data["is_active"],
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
        delete_tariff(tariff_id=tariff.pk)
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
