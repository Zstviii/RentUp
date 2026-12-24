from dataclasses import dataclass
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Literal

from django.utils import timezone

BillingType = Literal["per_day", "per_contract"]

CENT = Decimal("0.01")
ZERO = Decimal("0.00")
HOUR_MICROSECONDS = 60 * 60 * 1_000_000
DAY_MICROSECONDS = 24 * HOUR_MICROSECONDS


@dataclass(frozen=True)
class ServiceLine:
    name: str
    billing_type: BillingType
    unit_price: Decimal
    quantity: Decimal = Decimal("1.00")


@dataclass(frozen=True)
class RentalCostBreakdown:
    base_rent_amount: Decimal
    services_amount: Decimal
    late_fee_amount: Decimal
    fuel_fee_amount: Decimal
    damage_charges: Decimal
    penalties_amount: Decimal
    discount_amount: Decimal
    total_amount: Decimal
    billable_hours: int
    service_days: int
    late_hours: int
    fuel_shortage_percent: Decimal


def _decimal_value(value, *, name, minimum):
    try:
        result = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError(f"{name} должно быть числом.")

    if not result.is_finite() or result < minimum:
        raise ValueError(f"{name} имеет недопустимое значение.")

    return result


def _money(value):
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def _duration_microseconds(start, end):
    duration = end - start
    return (
        duration.days * 24 * 60 * 60 + duration.seconds
    ) * 1_000_000 + duration.microseconds


def _validate_aware_datetime(value, *, name):
    if not isinstance(value, datetime) or not timezone.is_aware(value):
        raise ValueError(f"{name} должна содержать дату, время и часовой пояс.")


def calculate_rental_cost(
    *,
    rental_start_at,
    rental_end_at,
    daily_rate,
    hourly_rate,
    late_fee_per_hour=ZERO,
    planned_return_at=None,
    services=(),
    issue_fuel_level=None,
    return_fuel_level=None,
    fuel_fee_per_percent=ZERO,
    damage_charges=ZERO,
    discount_amount=ZERO,
):
    _validate_aware_datetime(rental_start_at, name="Начальная дата аренды")
    _validate_aware_datetime(rental_end_at, name="Конечная дата аренды")

    if rental_end_at <= rental_start_at:
        raise ValueError("Окончание аренды должно быть позже её начала.")

    if planned_return_at is not None:
        _validate_aware_datetime(planned_return_at, name="Плановый возврат")

    daily_rate = _decimal_value(
        daily_rate,
        name="Суточная ставка",
        minimum=Decimal("0.01"),
    )
    hourly_rate = _decimal_value(
        hourly_rate,
        name="Почасовая ставка",
        minimum=Decimal("0.01"),
    )
    late_fee_per_hour = _decimal_value(
        late_fee_per_hour,
        name="Штраф за час просрочки",
        minimum=ZERO,
    )
    fuel_fee_per_percent = _decimal_value(
        fuel_fee_per_percent,
        name="Ставка за процентный пункт топлива",
        minimum=ZERO,
    )
    damage_charges = _decimal_value(
        damage_charges,
        name="Начисления за повреждения",
        minimum=ZERO,
    )
    discount_amount = _decimal_value(
        discount_amount,
        name="Скидка",
        minimum=ZERO,
    )

    duration_us = _duration_microseconds(rental_start_at, rental_end_at)
    full_days, remaining_us = divmod(duration_us, DAY_MICROSECONDS)
    extra_hours = (remaining_us + HOUR_MICROSECONDS - 1) // HOUR_MICROSECONDS
    billable_hours = full_days * 24 + extra_hours
    service_days = (duration_us + DAY_MICROSECONDS - 1) // DAY_MICROSECONDS

    base_rent = _money(
        daily_rate * Decimal(full_days) + hourly_rate * Decimal(extra_hours)
    )

    if services is None:
        raise ValueError("Список услуг не может быть None.")

    services_amount = ZERO
    for service in services:
        if not isinstance(service, ServiceLine):
            raise ValueError("Каждая услуга должна быть объектом ServiceLine.")
        if not isinstance(service.name, str) or not service.name.strip():
            raise ValueError("У услуги должно быть название.")
        if service.billing_type not in {"per_day", "per_contract"}:
            raise ValueError("Неизвестный тип тарификации услуги.")

        unit_price = _decimal_value(
            service.unit_price,
            name="Цена услуги",
            minimum=ZERO,
        )
        quantity = _decimal_value(
            service.quantity,
            name="Количество услуги",
            minimum=Decimal("0.01"),
        )

        billing_period = service_days if service.billing_type == "per_day" else 1
        services_amount += _money(unit_price * quantity * Decimal(billing_period))

    late_hours = 0
    if planned_return_at is not None and rental_end_at > planned_return_at:
        late_us = _duration_microseconds(planned_return_at, rental_end_at)
        late_hours = (late_us + HOUR_MICROSECONDS - 1) // HOUR_MICROSECONDS

    late_fee = _money(late_fee_per_hour * Decimal(late_hours))

    if (issue_fuel_level is None) != (return_fuel_level is None):
        raise ValueError("Укажите уровень топлива и при выдаче, и при возврате.")

    fuel_shortage = ZERO
    if issue_fuel_level is not None:
        issue_fuel = _decimal_value(
            issue_fuel_level,
            name="Топливо при выдаче",
            minimum=ZERO,
        )
        return_fuel = _decimal_value(
            return_fuel_level,
            name="Топливо при возврате",
            minimum=ZERO,
        )
        if issue_fuel > 100 or return_fuel > 100:
            raise ValueError("Уровень топлива должен быть от 0 до 100 процентов.")

        fuel_shortage = max(ZERO, issue_fuel - return_fuel)

    fuel_fee = _money(fuel_shortage * fuel_fee_per_percent)
    penalties = _money(late_fee + fuel_fee + damage_charges)
    discount = _money(discount_amount)

    if discount > base_rent + services_amount:
        raise ValueError("Скидка не может превышать аренду и стоимость услуг.")

    total = _money(base_rent + services_amount + penalties - discount)

    return RentalCostBreakdown(
        base_rent_amount=base_rent,
        services_amount=_money(services_amount),
        late_fee_amount=late_fee,
        fuel_fee_amount=fuel_fee,
        damage_charges=_money(damage_charges),
        penalties_amount=penalties,
        discount_amount=discount,
        total_amount=total,
        billable_hours=billable_hours,
        service_days=service_days,
        late_hours=late_hours,
        fuel_shortage_percent=fuel_shortage.quantize(CENT),
    )
