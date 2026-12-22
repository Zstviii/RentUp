from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q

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
        vehicles = vehicles.select_for_update()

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
        has_active_contract = vehicle.contracts.filter(
            status__in=("confirmed", "in_rent")
        ).exists()
        if has_active_contract:
            raise ValidationError(
                "Нельзя архивировать автомобиль с действующим договором."
            )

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
        validate_vehicle_status(vehicle, status)
        vehicle.status = status
        vehicle.save(update_fields=["status"])
    return vehicle


def bulk_set_vehicle_status(*, vehicle_ids, status):
    success = []
    rejected = []
    if status not in {value for value, _ in Vehicle.Status.choices}:
        raise ValueError("Выберите допустимое состояние автомобиля.")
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


def archive_vehicle(*, vehicle_id):
    return set_vehicle_status(
        vehicle_id=vehicle_id,
        status=Vehicle.Status.ARCHIVED,
    )


def is_vehicle_ready_for_new_contract(*, vehicle_id):
    vehicle = _get_vehicle_or_raise(vehicle_id)
    return vehicle.is_ready_for_new_contract()


@transaction.atomic
def delete_vehicle(*, vehicle_id):
    vehicle = _get_vehicle_or_raise(vehicle_id, lock=True)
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
