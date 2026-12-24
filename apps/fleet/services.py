from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from apps.accounts.models import UserProfile
from apps.accounts.permissions import has_role
from apps.audit.models import AuditEntry
from apps.audit.services import record_action
from apps.fleet.models import Tariff, Vehicle


def _required_text(value, *, field_name):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Укажите {field_name}.")
    return value.strip()


def _validate_vehicle_id(vehicle_id):
    if type(vehicle_id) is not int or vehicle_id <= 0:
        raise ValueError("Укажите корректный id автомобиля.")


def _get_vehicle_or_raise(vehicle_id, *, lock=False):
    _validate_vehicle_id(vehicle_id)
    vehicles = Vehicle.objects.select_related("tariff")
    if lock:
        vehicles = vehicles.select_for_update(of=("self",))

    try:
        return vehicles.get(pk=vehicle_id)
    except Vehicle.DoesNotExist:
        raise Vehicle.DoesNotExist(
            f"Автомобиль с id={vehicle_id} не найден."
        ) from None


def _get_tariff_or_raise(tariff_id, *, lock=False):
    tariffs = Tariff.objects.all()
    if lock:
        tariffs = tariffs.select_for_update()
    try:
        return tariffs.get(pk=tariff_id)
    except Tariff.DoesNotExist:
        raise Tariff.DoesNotExist(f"Тариф с id={tariff_id} не найден.") from None


def validate_vehicle_status(vehicle, status):
    valid_statuses = {value for value, _ in Vehicle.Status.choices}
    if not isinstance(status, str) or status not in valid_statuses:
        raise ValueError(f"Неизвестное состояние автомобиля: {status}")

    if status == Vehicle.Status.ARCHIVED:
        raise ValidationError("Для архивирования используйте отдельное действие.")

    if status == Vehicle.Status.READY and not vehicle.is_ready_for_new_contract():
        raise ValidationError(
            "Автомобиль можно подготовить к аренде только с активным тарифом "
            "подходящего класса."
        )


def create_tariff(
    *,
    name,
    vehicle_class,
    daily_rate,
    hourly_rate,
    late_fee_per_hour=Decimal("0.00"),
    fuel_fee_per_percent=Decimal("0.00"),
):
    return Tariff.objects.create(
        name=_required_text(name, field_name="название тарифа"),
        vehicle_class=_required_text(
            vehicle_class,
            field_name="класс автомобиля для тарифа",
        ),
        daily_rate=daily_rate,
        hourly_rate=hourly_rate,
        late_fee_per_hour=late_fee_per_hour,
        fuel_fee_per_percent=fuel_fee_per_percent,
    )


@transaction.atomic
def create_vehicle(
    *,
    registration_number,
    vin,
    make,
    model,
    vehicle_class,
    tariff_id,
    mileage=0,
    fuel_level=Decimal("100.00"),
    status=Vehicle.Status.READY,
):
    if type(tariff_id) is not int or tariff_id <= 0:
        raise ValueError("Укажите корректный id тарифа.")

    tariff = _get_tariff_or_raise(tariff_id, lock=True)
    vehicle = Vehicle(
        registration_number=_required_text(
            registration_number,
            field_name="государственный номер",
        ),
        vin=_required_text(vin, field_name="VIN автомобиля"),
        make=_required_text(make, field_name="марку автомобиля"),
        model=_required_text(model, field_name="модель автомобиля"),
        vehicle_class=_required_text(
            vehicle_class,
            field_name="класс автомобиля",
        ),
        tariff=tariff,
        mileage=mileage,
        fuel_level=fuel_level,
        status=status,
    )
    validate_vehicle_status(vehicle, status)
    vehicle.save()
    return vehicle


def get_vehicle(*, vehicle_id):
    return _get_vehicle_or_raise(vehicle_id)


def find_vehicles(*, vehicle_class=None, status=None, search=None):
    vehicles = Vehicle.objects.select_related("tariff").all()

    if status is None:
        vehicles = vehicles.filter(
            status__in=(Vehicle.Status.READY, Vehicle.Status.MAINTENANCE)
        )

    if vehicle_class is not None:
        vehicle_class = _required_text(
            vehicle_class,
            field_name="класс автомобиля",
        )
        vehicles = vehicles.filter(vehicle_class=vehicle_class)

    if status is not None:
        valid_statuses = {value for value, _ in Vehicle.Status.choices}
        if not isinstance(status, str) or status not in valid_statuses:
            raise ValueError(f"Неизвестное состояние автомобиля: {status}")
        vehicles = vehicles.filter(status=status)

    if search is not None:
        if not isinstance(search, str):
            raise ValueError("Поисковый запрос должен быть текстом.")

        search = search.strip()
        if search:
            vehicles = vehicles.filter(
                Q(registration_number__icontains=search)
                | Q(vin__icontains=search)
                | Q(make__icontains=search)
                | Q(model__icontains=search)
            )

    return vehicles.order_by("registration_number")


def update_vehicle(
    *,
    vehicle_id,
    registration_number,
    vin,
    make,
    model,
    vehicle_class,
    tariff_id,
    mileage,
    fuel_level,
    status,
):
    if type(tariff_id) is not int or tariff_id <= 0:
        raise ValueError("Укажите корректный id тарифа.")

    with transaction.atomic():
        vehicle = _get_vehicle_or_raise(vehicle_id, lock=True)
        if (
            vehicle.status == Vehicle.Status.ARCHIVED
            or status == Vehicle.Status.ARCHIVED
        ):
            raise ValidationError(
                "Архивирование и восстановление выполняются отдельными действиями."
            )
        new_vehicle_class = _required_text(
            vehicle_class,
            field_name="класс автомобиля",
        )
        has_active_contract = vehicle.contracts.filter(
            status__in=("confirmed", "in_rent")
        ).exists()
        if has_active_contract and vehicle.vehicle_class != new_vehicle_class:
            raise ValidationError(
                "Нельзя менять класс автомобиля с действующим договором."
            )

        vehicle.registration_number = _required_text(
            registration_number,
            field_name="государственный номер",
        )
        vehicle.vin = _required_text(vin, field_name="VIN автомобиля")
        vehicle.make = _required_text(make, field_name="марку автомобиля")
        vehicle.model = _required_text(model, field_name="модель автомобиля")
        vehicle.vehicle_class = new_vehicle_class
        vehicle.tariff = _get_tariff_or_raise(tariff_id)
        vehicle.mileage = mileage
        vehicle.fuel_level = fuel_level
        vehicle.status = status

        validate_vehicle_status(vehicle, status)
        vehicle.save()

    return vehicle


def set_vehicle_status(*, vehicle_id, status):
    with transaction.atomic():
        vehicle = _get_vehicle_or_raise(vehicle_id, lock=True)
        if (
            status == Vehicle.Status.ARCHIVED
            or vehicle.status == Vehicle.Status.ARCHIVED
        ):
            raise ValidationError(
                "Архивирование и восстановление выполняются отдельными действиями."
            )
        validate_vehicle_status(vehicle, status)
        vehicle.status = status
        vehicle.save(update_fields=["status"])
    return vehicle


def _require_archive_access(actor):
    if not getattr(actor, "is_active", False) or not has_role(
        actor, UserProfile.Role.ADMINISTRATOR, UserProfile.Role.MANAGER
    ):
        raise PermissionDenied


def _has_blocking_contracts(vehicle):
    return vehicle.contracts.filter(
        status__in=("confirmed", "in_rent")
    ).exists()


def _archive_action(
    vehicle,
    *,
    actor,
    action,
    result,
    message="",
    previous=None,
    new=None,
):
    return record_action(
        action=action,
        object_type="vehicle",
        object_id=vehicle.pk,
        object_label=str(vehicle),
        result=result,
        message=message,
        actor=actor,
        previous_values=previous or {},
        new_values=new or {},
    )


def _record_archive_failure(*, vehicle, vehicle_id, actor, action, error):
    message = (
        "; ".join(error.messages)
        if hasattr(error, "messages")
        else str(error)
    )
    if vehicle is not None:
        _archive_action(
            vehicle,
            actor=actor,
            action=action,
            result=AuditEntry.Result.FAILURE,
            message=message,
            new={"vehicle_id": vehicle_id},
        )
        return
    record_action(
        action=action,
        object_type="vehicle",
        object_id=vehicle_id,
        object_label=f"Автомобиль ID {vehicle_id}",
        result=AuditEntry.Result.FAILURE,
        message=message,
        actor=actor,
    )


def archive_vehicle(*, vehicle_id, actor=None):
    _require_archive_access(actor)
    vehicle = None
    try:
        with transaction.atomic():
            vehicle = _get_vehicle_or_raise(vehicle_id, lock=True)
            if vehicle.status == Vehicle.Status.ARCHIVED:
                raise ValidationError("Автомобиль уже находится в архиве.")
            if _has_blocking_contracts(vehicle):
                raise ValidationError(
                    "Нельзя архивировать автомобиль с действующим договором."
                )

            previous_status = vehicle.status
            vehicle.status = Vehicle.Status.ARCHIVED
            vehicle.archived_at = timezone.now()
            vehicle.archived_at_is_unknown = False
            vehicle.archived_from_status = previous_status
            vehicle.save(
                update_fields=(
                    "status",
                    "archived_at",
                    "archived_at_is_unknown",
                    "archived_from_status",
                )
            )
            _archive_action(
                vehicle,
                actor=actor,
                action=AuditEntry.Action.VEHICLE_ARCHIVED,
                result=AuditEntry.Result.SUCCESS,
                previous={"status": previous_status},
                new={
                    "status": Vehicle.Status.ARCHIVED,
                    "archived_at": vehicle.archived_at.isoformat(),
                    "archived_at_is_unknown": False,
                },
            )
    except (ValueError, ValidationError, Vehicle.DoesNotExist) as error:
        _record_archive_failure(
            vehicle=vehicle,
            vehicle_id=vehicle_id,
            actor=actor,
            action=AuditEntry.Action.VEHICLE_ARCHIVED,
            error=error,
        )
        raise
    except IntegrityError as error:
        failure = ValidationError(
            "Не удалось архивировать автомобиль: проверьте действующие договоры."
        )
        _record_archive_failure(
            vehicle=vehicle,
            vehicle_id=vehicle_id,
            actor=actor,
            action=AuditEntry.Action.VEHICLE_ARCHIVED,
            error=failure,
        )
        raise failure from error
    return vehicle


def restore_vehicle(*, vehicle_id, actor=None):
    _require_archive_access(actor)
    vehicle = None
    try:
        with transaction.atomic():
            vehicle = _get_vehicle_or_raise(vehicle_id, lock=True)
            if vehicle.status != Vehicle.Status.ARCHIVED:
                raise ValidationError("Автомобиль не находится в архиве.")
            if _has_blocking_contracts(vehicle):
                raise ValidationError(
                    "Нельзя восстановить автомобиль с действующим договором."
                )

            restore_status = vehicle.archived_from_status
            if restore_status not in (
                Vehicle.Status.READY,
                Vehicle.Status.MAINTENANCE,
            ):
                raise ValidationError(
                    "Не удалось определить состояние автомобиля до архивирования."
                )
            if restore_status == Vehicle.Status.READY:
                tariff = Tariff.objects.select_for_update().get(pk=vehicle.tariff_id)
                if (
                    not tariff.is_active
                    or tariff.vehicle_class != vehicle.vehicle_class
                ):
                    raise ValidationError(
                        "Для восстановления в состояние «Готов к аренде» нужен "
                        "активный тариф подходящего класса."
                    )

            previous_status = vehicle.status
            archived_at = vehicle.archived_at
            vehicle.status = restore_status
            vehicle.archived_at = None
            vehicle.archived_at_is_unknown = False
            vehicle.archived_from_status = None
            vehicle.save(
                update_fields=(
                    "status",
                    "archived_at",
                    "archived_at_is_unknown",
                    "archived_from_status",
                )
            )
            _archive_action(
                vehicle,
                actor=actor,
                action=AuditEntry.Action.VEHICLE_RESTORED,
                result=AuditEntry.Result.SUCCESS,
                previous={
                    "status": previous_status,
                    "archived_at": archived_at.isoformat() if archived_at else "",
                },
                new={"status": restore_status},
            )
    except (
        ValueError,
        ValidationError,
        Vehicle.DoesNotExist,
        Tariff.DoesNotExist,
    ) as error:
        _record_archive_failure(
            vehicle=vehicle,
            vehicle_id=vehicle_id,
            actor=actor,
            action=AuditEntry.Action.VEHICLE_RESTORED,
            error=error,
        )
        raise
    except IntegrityError as error:
        failure = ValidationError(
            "Не удалось восстановить автомобиль: проверьте договоры и активность тарифа."
        )
        _record_archive_failure(
            vehicle=vehicle,
            vehicle_id=vehicle_id,
            actor=actor,
            action=AuditEntry.Action.VEHICLE_RESTORED,
            error=failure,
        )
        raise failure from error
    return vehicle


def bulk_set_vehicle_status(*, vehicle_ids, status):
    success = []
    rejected = []
    if status not in {value for value, _ in Vehicle.Status.choices}:
        raise ValueError("Выберите допустимое состояние автомобиля.")
    if status == Vehicle.Status.ARCHIVED:
        raise ValueError("Для архивирования используйте отдельное действие.")
    if not vehicle_ids:
        raise ValueError("Не выбраны автомобили.")

    for vehicle_id in vehicle_ids:
        try:
            vehicle = set_vehicle_status(vehicle_id=vehicle_id, status=status)
            success.append({
                "id": vehicle.pk,
                "label": str(vehicle),
            })
        except (Vehicle.DoesNotExist, ValidationError, ValueError) as error:
            rejected.append({
                "id": vehicle_id,
                "label": f"Автомобиль ID {vehicle_id}",
                "reason": "; ".join(error.messages) if hasattr(error, "messages") else str(error),
            })
    return success, rejected


def bulk_set_tariff_status(*, tariff_ids, is_active):
    success = []
    rejected = []
    if not isinstance(is_active, bool):
        raise ValueError("Выберите допустимый статус тарифа.")
    if not tariff_ids:
        raise ValueError("Не выбраны тарифы.")

    for tariff_id in tariff_ids:
        try:
            with transaction.atomic():
                tariff = Tariff.objects.select_for_update().get(pk=tariff_id)
                tariff.is_active = is_active
                tariff.save(update_fields=("is_active",))
            success.append({
                "id": tariff.pk,
                "label": tariff.name,
            })
        except Tariff.DoesNotExist:
            rejected.append({
                "id": tariff_id,
                "label": f"Тариф ID {tariff_id}",
                "reason": "Тариф не найден.",
            })
        except (ValidationError, IntegrityError) as error:
            rejected.append({
                "id": tariff_id,
                "label": f"Тариф ID {tariff_id}",
                "reason": "; ".join(error.messages) if hasattr(error, "messages") else str(error),
            })
    return success, rejected


def is_vehicle_ready_for_new_contract(*, vehicle_id):
    vehicle = _get_vehicle_or_raise(vehicle_id)
    return vehicle.is_ready_for_new_contract()


@transaction.atomic
def delete_vehicle(*, vehicle_id):
    vehicle = _get_vehicle_or_raise(vehicle_id, lock=True)
    if vehicle.status == Vehicle.Status.ARCHIVED:
        raise ValidationError("Архивный автомобиль нельзя удалить.")
    if vehicle.contracts.exists():
        raise ValidationError(
            "Нельзя удалить автомобиль, связанный с договорами аренды."
        )
    vehicle.delete()


@transaction.atomic
def update_tariff(
    *,
    tariff_id,
    name,
    vehicle_class,
    daily_rate,
    hourly_rate,
    late_fee_per_hour,
    fuel_fee_per_percent,
    is_active,
):
    if type(tariff_id) is not int or tariff_id <= 0:
        raise ValueError("Укажите корректный id тарифа.")
    try:
        tariff = Tariff.objects.select_for_update().get(pk=tariff_id)
    except Tariff.DoesNotExist:
        raise Tariff.DoesNotExist(f"Тариф с id={tariff_id} не найден.") from None

    tariff.name = _required_text(name, field_name="название тарифа")
    tariff.vehicle_class = _required_text(
        vehicle_class,
        field_name="класс автомобиля для тарифа",
    )
    tariff.daily_rate = daily_rate
    tariff.hourly_rate = hourly_rate
    tariff.late_fee_per_hour = late_fee_per_hour
    tariff.fuel_fee_per_percent = fuel_fee_per_percent
    tariff.is_active = bool(is_active)
    tariff.save()
    return tariff


@transaction.atomic
def delete_tariff(*, tariff_id):
    if type(tariff_id) is not int or tariff_id <= 0:
        raise ValueError("Укажите корректный id тарифа.")
    try:
        tariff = Tariff.objects.select_for_update().get(pk=tariff_id)
    except Tariff.DoesNotExist:
        raise Tariff.DoesNotExist(f"Тариф с id={tariff_id} не найден.") from None
    if tariff.vehicles.exists() or tariff.contracts.exists():
        raise ValidationError(
            "Нельзя удалить тариф, используемый автомобилями или договорами."
        )
    tariff.delete()
