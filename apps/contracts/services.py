from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Exists, F, OuterRef
from django.utils import timezone

from apps.accounts.models import UserProfile
from apps.audit.models import AuditEntry
from apps.audit.services import record_action
from apps.contracts.models import (
    AdditionalService,
    ContractService,
    RentalContract,
)
from apps.contracts.pricing import ServiceLine, calculate_rental_cost
from apps.fleet.models import Vehicle
from apps.notifications.models import Notification
from apps.notifications.services import notify_contract_customer

User = get_user_model()


@dataclass(frozen=True)
class ServiceSelection:
    service_id: int
    quantity: Decimal = Decimal("1.00")


def _decimal_value(value, *, field_name):
    try:
        result = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise ValidationError(f"{field_name} должно быть числом.")

    if not result.is_finite() or result < 0:
        raise ValidationError(f"{field_name} не может быть отрицательным.")

    return result


def _validate_request(
    *,
    customer_id,
    vehicle_id,
    starts_at,
    ends_at,
    deposit,
    discount_amount,
):
    if type(customer_id) is not int or customer_id <= 0:
        raise ValidationError("Укажите корректный аккаунт клиента.")

    if type(vehicle_id) is not int or vehicle_id <= 0:
        raise ValidationError("Укажите корректный автомобиль.")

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

    deposit = _decimal_value(deposit, field_name="Залог")
    discount_amount = _decimal_value(discount_amount, field_name="Скидка")

    return vehicle_id, deposit, discount_amount


def _normalize_service_selections(selections):
    if selections is None:
        raise ValidationError("Список дополнительных услуг не может быть None.")

    try:
        selections = tuple(selections)
    except TypeError:
        raise ValidationError("Услуги должны быть переданы коллекцией.")

    normalized = []
    seen_service_ids = set()

    for selection in selections:
        if not isinstance(selection, ServiceSelection):
            raise ValidationError(
                "Каждая услуга должна быть объектом ServiceSelection."
            )
        if type(selection.service_id) is not int or selection.service_id <= 0:
            raise ValidationError("Укажите корректный id дополнительной услуги.")
        if selection.service_id in seen_service_ids:
            raise ValidationError("Одну услугу нельзя добавить в договор дважды.")

        try:
            quantity = Decimal(str(selection.quantity))
        except (InvalidOperation, TypeError, ValueError):
            raise ValidationError("Количество услуги должно быть числом.")

        if not quantity.is_finite() or quantity <= 0:
            raise ValidationError("Количество услуги должно быть больше нуля.")

        normalized.append(ServiceSelection(selection.service_id, quantity))
        seen_service_ids.add(selection.service_id)

    return tuple(normalized)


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


def _ready_vehicle_queryset():
    return Vehicle.objects.filter(
        status=Vehicle.Status.READY,
        tariff__is_active=True,
        tariff__vehicle_class=F("vehicle_class"),
    )


def available_vehicle_classes():
    return (
        _ready_vehicle_queryset()
        .order_by("vehicle_class")
        .values_list("vehicle_class", flat=True)
        .distinct()
    )


def ready_vehicles_for_class(*, vehicle_class):
    return (
        _ready_vehicle_queryset()
        .filter(vehicle_class=vehicle_class)
        .select_related("tariff")
        .order_by("registration_number")
    )


def _available_vehicle_queryset(*, starts_at, ends_at, vehicle_class=None):
    blocking_contracts = RentalContract.objects.filter(
        vehicle_id=OuterRef("pk"),
        status__in=(
            RentalContract.Status.CONFIRMED,
            RentalContract.Status.IN_RENT,
        ),
        starts_at__lt=ends_at,
        ends_at__gt=starts_at,
    )

    vehicles = _ready_vehicle_queryset()
    if vehicle_class is not None:
        vehicles = vehicles.filter(vehicle_class=vehicle_class)

    return (
        vehicles
        .annotate(has_blocking_contract=Exists(blocking_contracts))
        .filter(has_blocking_contract=False)
        .order_by("registration_number")
    )


def available_vehicles_for_period(*, starts_at, ends_at, vehicle_class=None):
    return _available_vehicle_queryset(
        starts_at=starts_at,
        ends_at=ends_at,
        vehicle_class=vehicle_class,
    ).select_related("tariff")


def _service_total(*, service, quantity, service_days):
    billing_period = (
        service_days
        if service.billing_type == AdditionalService.BillingType.PER_DAY
        else 1
    )
    amount = service.price * quantity * Decimal(billing_period)
    return amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def create_rental_contract(
    *,
    customer_id,
    vehicle_id,
    starts_at,
    ends_at,
    deposit=Decimal("0.00"),
    discount_amount=Decimal("0.00"),
    services=(),
    actor=None,
):
    vehicle_id, deposit, discount_amount = _validate_request(
        customer_id=customer_id,
        vehicle_id=vehicle_id,
        starts_at=starts_at,
        ends_at=ends_at,
        deposit=deposit,
        discount_amount=discount_amount,
    )
    service_selections = _normalize_service_selections(services)
    rental_start_date = timezone.localtime(starts_at).date()
    rental_end_date = timezone.localtime(ends_at).date()

    customer = (
        User.objects.filter(
            pk=customer_id,
            is_active=True,
            profile__role=UserProfile.Role.CUSTOMER,
            profile__verification_status=UserProfile.VerificationStatus.APPROVED,
        )
        .select_related("profile")
        .first()
    )
    if customer is None:
        raise User.DoesNotExist(f"Подтверждённый аккаунт клиента {customer_id} не найден.")

    if not customer.profile.driving_license_covers(
        rental_start_date,
        rental_end_date,
    ):
        raise ValidationError(
            "Водительское удостоверение должно действовать в течение всего срока аренды."
        )

    candidate_ids = list(
        _available_vehicle_queryset(
            starts_at=starts_at,
            ends_at=ends_at,
        ).filter(pk=vehicle_id).values_list("pk", flat=True)
    )

    if not candidate_ids:
        raise ValidationError(
            "Выбранный автомобиль занят или не готов к аренде на этот период."
        )

    service_ids = [selection.service_id for selection in service_selections]

    try:
        with transaction.atomic():
            customer = User.objects.select_for_update().filter(
                pk=customer_id,
                is_active=True,
            ).first()
            profile = (
                UserProfile.objects.select_for_update()
                .filter(
                    user_id=customer_id,
                    role=UserProfile.Role.CUSTOMER,
                    verification_status=UserProfile.VerificationStatus.APPROVED,
                )
                .first()
                if customer is not None
                else None
            )
            if customer is None or profile is None:
                raise User.DoesNotExist(
                    f"Подтверждённый аккаунт клиента {customer_id} не найден."
                )

            if not profile.driving_license_covers(
                rental_start_date,
                rental_end_date,
            ):
                raise ValidationError(
                    "Водительское удостоверение должно действовать в течение всего срока аренды."
                )

            selected_services = {
                service.pk: service
                for service in AdditionalService.objects.select_for_update().filter(
                    pk__in=service_ids,
                    is_active=True,
                )
            }
            if len(selected_services) != len(service_selections):
                raise ValidationError(
                    "Одна из дополнительных услуг отсутствует или неактивна."
                )

            for candidate_id in candidate_ids:
                vehicle = (
                    Vehicle.objects.select_for_update()
                    .select_related("tariff")
                    .filter(pk=candidate_id)
                    .first()
                )
                if vehicle is None or not vehicle.is_ready_for_new_contract():
                    continue
                if _has_blocking_overlap(
                    vehicle_id=vehicle.pk,
                    starts_at=starts_at,
                    ends_at=ends_at,
                ):
                    continue

                service_lines = []
                for selection in service_selections:
                    service = selected_services[selection.service_id]
                    service_lines.append(
                        ServiceLine(
                            name=service.name,
                            billing_type=service.billing_type,
                            unit_price=service.price,
                            quantity=selection.quantity,
                        )
                    )

                breakdown = calculate_rental_cost(
                    rental_start_at=starts_at,
                    rental_end_at=ends_at,
                    daily_rate=vehicle.tariff.daily_rate,
                    hourly_rate=vehicle.tariff.hourly_rate,
                    late_fee_per_hour=vehicle.tariff.late_fee_per_hour,
                    services=service_lines,
                    fuel_fee_per_percent=vehicle.tariff.fuel_fee_per_percent,
                    discount_amount=discount_amount,
                )

                contract = RentalContract(
                    customer=customer,
                    vehicle=vehicle,
                    created_by=actor if getattr(actor, "is_authenticated", False) else None,
                    tariff=vehicle.tariff,
                    tariff_daily_rate=vehicle.tariff.daily_rate,
                    tariff_hourly_rate=vehicle.tariff.hourly_rate,
                    tariff_late_fee_per_hour=vehicle.tariff.late_fee_per_hour,
                    tariff_fuel_fee_per_percent=vehicle.tariff.fuel_fee_per_percent,
                    starts_at=starts_at,
                    ends_at=ends_at,
                    status=RentalContract.Status.CONFIRMED,
                    deposit=deposit,
                    discount_amount=discount_amount,
                    estimated_amount=breakdown.total_amount,
                )
                contract.save()

                for selection in service_selections:
                    service = selected_services[selection.service_id]
                    ContractService.objects.create(
                        contract=contract,
                        service=service,
                        service_name=service.name,
                        quantity=selection.quantity,
                        billing_type=service.billing_type,
                        unit_price=service.price,
                        total_amount=_service_total(
                            service=service,
                            quantity=selection.quantity,
                            service_days=breakdown.service_days,
                        ),
                    )

                record_action(
                    action=AuditEntry.Action.CONTRACT_CREATED,
                    object_type="rental_contract",
                    object_id=contract.pk,
                    object_label=f"Договор №{contract.pk}",
                    actor=actor,
                    new_values={
                        "customer_id": contract.customer_id,
                        "vehicle_id": contract.vehicle_id,
                        "status": contract.status,
                        "starts_at": contract.starts_at.isoformat(),
                        "ends_at": contract.ends_at.isoformat(),
                        "estimated_amount": str(contract.estimated_amount),
                    },
                )
                notify_contract_customer(
                    contract=contract,
                    event_type=Notification.EventType.CONTRACT_CREATED,
                    title="Договор оформлен",
                    message=f"Создан договор аренды №{contract.pk}.",
                )

                return contract

            raise ValidationError(
                "Выбранный автомобиль стал недоступен на этот период. Выберите другой."
            )
    except IntegrityError as error:
        cause = error.__cause__
        sqlstate = getattr(cause, "sqlstate", None) or getattr(cause, "pgcode", None)
        if sqlstate == "23P01":
            raise ValidationError(
                "Автомобиль уже зарезервирован на пересекающийся период."
            ) from error
        raise
