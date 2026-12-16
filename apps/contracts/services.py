from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from apps.clients.models import Client
from apps.contracts.models import RentalContract
from apps.fleet.models import Vehicle


def _validate_request(*, client_id, vehicle_class, starts_at, ends_at, deposit):
    if type(client_id) is not int or client_id <= 0:
        raise ValidationError("Укажите корректный id клиента.")

    if not isinstance(vehicle_class, str) or not vehicle_class.strip():
        raise ValidationError("Укажите класс автомобиля.")

    if not isinstance(starts_at, datetime) or not timezone.is_aware(starts_at):
        raise ValidationError(
            "Начало аренды должно быть датой со временем и часовым поясом."
        )

    if not isinstance(ends_at, datetime) or not timezone.is_aware(ends_at):
        raise ValidationError(
            "Окончание аренды должно быть датой со временем и часовым поясом."
        )

    if ends_at <= starts_at:
        raise ValidationError("Окончание аренды должно быть позже её начала.")

    try:
        deposit = Decimal(str(deposit))
    except (InvalidOperation, TypeError, ValueError):
        raise ValidationError("Залог должен быть числом.")

    if not deposit.is_finite() or deposit < 0:
        raise ValidationError("Залог не может быть отрицательным.")

    return vehicle_class.strip(), deposit


def _has_blocking_overlap(*, vehicle_id, starts_at, ends_at):
    return RentalContract.objects.filter(
        vehicle_id=vehicle_id,
        status__in=(
            RentalContract.Status.CONFIRMED,
            RentalContract.Status.IN_RENT,
        ),
        starts_at__lt=ends_at,
        ends_at__gt=starts_at,
    ).exists()


def _calculate_preliminary_amount(*, daily_rate, starts_at, ends_at):
    duration = ends_at - starts_at

    duration_microseconds = (
        duration.days * 24 * 60 * 60 + duration.seconds
    ) * 1_000_000 + duration.microseconds
    day_microseconds = 24 * 60 * 60 * 1_000_000
    hour_microseconds = 60 * 60 * 1_000_000

    full_days, remaining_microseconds = divmod(
        duration_microseconds,
        day_microseconds,
    )
    extra_hours = (remaining_microseconds + hour_microseconds - 1) // hour_microseconds

    billable_hours = full_days * 24 + extra_hours
    amount = daily_rate * Decimal(billable_hours) / Decimal(24)

    return amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def create_rental_contract(
    *,
    client_id,
    vehicle_class,
    starts_at,
    ends_at,
    deposit=Decimal("0.00"),
):
    vehicle_class, deposit = _validate_request(
        client_id=client_id,
        vehicle_class=vehicle_class,
        starts_at=starts_at,
        ends_at=ends_at,
        deposit=deposit,
    )

    client = Client.objects.filter(pk=client_id).first()
    if client is None:
        raise Client.DoesNotExist(f"Клиент с id={client_id} не найден.")

    if not client.has_valid_license():
        raise ValidationError("Срок действия водительского удостоверения истёк.")

    candidate_ids = list(
        Vehicle.objects.filter(
            status=Vehicle.Status.READY,
            vehicle_class=vehicle_class,
            tariff__vehicle_class=vehicle_class,
            tariff__is_active=True,
        )
        .order_by("registration_number")
        .values_list("pk", flat=True)
    )

    candidate_ids = [
        vehicle_id
        for vehicle_id in candidate_ids
        if not _has_blocking_overlap(
            vehicle_id=vehicle_id,
            starts_at=starts_at,
            ends_at=ends_at,
        )
    ]

    if not candidate_ids:
        raise ValidationError(
            "Нет свободного автомобиля подходящего класса на этот период."
        )

    with transaction.atomic():
        client = Client.objects.select_for_update().filter(pk=client_id).first()
        if client is None:
            raise Client.DoesNotExist(f"Клиент с id={client_id} не найден.")

        if not client.has_valid_license():
            raise ValidationError("Срок действия водительского удостоверения истёк.")

        for vehicle_id in candidate_ids:
            vehicle = (
                Vehicle.objects.select_for_update()
                .select_related("tariff")
                .filter(pk=vehicle_id)
                .first()
            )

            if vehicle is None:
                continue

            if not vehicle.is_ready_for_new_contract():
                continue

            if vehicle.vehicle_class != vehicle_class:
                continue

            if _has_blocking_overlap(
                vehicle_id=vehicle.pk,
                starts_at=starts_at,
                ends_at=ends_at,
            ):
                continue

            estimated_amount = _calculate_preliminary_amount(
                daily_rate=vehicle.tariff.daily_rate,
                starts_at=starts_at,
                ends_at=ends_at,
            )

            contract = RentalContract(
                client=client,
                vehicle=vehicle,
                tariff=vehicle.tariff,
                starts_at=starts_at,
                ends_at=ends_at,
                status=RentalContract.Status.CONFIRMED,
                deposit=deposit,
                estimated_amount=estimated_amount,
            )
            contract.save()
            return contract

    raise ValidationError(
        "Автомобили этого класса стали недоступны на выбранный период."
    )
