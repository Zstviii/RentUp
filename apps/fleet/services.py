from decimal import Decimal

from apps.fleet.models import Tariff, Vehicle


def create_tariff(
    *,
    name,
    vehicle_class,
    daily_rate,
    hourly_rate,
    late_fee_per_hour=Decimal("0.00"),
    fuel_fee_per_percent=Decimal("0.00"),
):
    if not isinstance(name, str) or not name.strip():
        raise ValueError("Укажите название тарифа.")

    if not isinstance(vehicle_class, str) or not vehicle_class.strip():
        raise ValueError("Укажите класс автомобиля для тарифа.")

    return Tariff.objects.create(
        name=name.strip(),
        vehicle_class=vehicle_class.strip(),
        daily_rate=daily_rate,
        hourly_rate=hourly_rate,
        late_fee_per_hour=late_fee_per_hour,
        fuel_fee_per_percent=fuel_fee_per_percent,
    )


def find_vehicles(*, vehicle_class=None, status=None):
    vehicles = Vehicle.objects.select_related("tariff").all()

    if vehicle_class is not None:
        if not isinstance(vehicle_class, str) or not vehicle_class.strip():
            raise ValueError("Класс автомобиля не может быть пустым.")
        vehicles = vehicles.filter(vehicle_class=vehicle_class.strip())

    valid_statuses = {value for value, _ in Vehicle.Status.choices}
    if status is not None:
        if status not in valid_statuses:
            raise ValueError(f"Неизвестное состояние автомобиля: {status}")
        vehicles = vehicles.filter(status=status)

    return vehicles.order_by("registration_number")


def set_vehicle_status(*, vehicle_id, status):
    valid_statuses = {value for value, _ in Vehicle.Status.choices}
    if status not in valid_statuses:
        raise ValueError(f"Неизвестное состояние автомобиля: {status}")

    vehicle = Vehicle.objects.filter(pk=vehicle_id).first()
    if vehicle is None:
        raise Vehicle.DoesNotExist(f"Автомобиль с id={vehicle_id} не найден.")

    vehicle.status = status
    vehicle.save(update_fields=["status"])
    return vehicle


def is_vehicle_ready_for_new_contract(*, vehicle_id):
    vehicle = Vehicle.objects.select_related("tariff").filter(pk=vehicle_id).first()
    if vehicle is None:
        raise Vehicle.DoesNotExist(f"Автомобиль с id={vehicle_id} не найден.")

    return vehicle.is_ready_for_new_contract()
