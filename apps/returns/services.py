from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.utils import timezone

from apps.audit.models import AuditEntry
from apps.audit.services import record_action
from apps.contracts.models import ContractCharge, RentalContract
from apps.contracts.pricing import ServiceLine, calculate_rental_cost
from apps.fleet.models import Vehicle
from apps.notifications.models import Notification
from apps.notifications.services import notify_contract_customer
from apps.returns.models import ContractEvent, RentalIssue, RentalReturn


def _validate_contract_id(contract_id):
    if type(contract_id) is not int or contract_id <= 0:
        raise ValidationError("Укажите корректный id договора.")


def _validate_timestamp(value, *, field_name):
    if not isinstance(value, datetime) or not timezone.is_aware(value):
        raise ValidationError(
            f"{field_name} должна содержать дату, время и часовой пояс."
        )


def _validate_readings(*, mileage, fuel_level, field_name):
    if type(mileage) is not int or mileage < 0:
        raise ValidationError(f"{field_name}: пробег должен быть целым числом от 0.")

    try:
        fuel_level = Decimal(str(fuel_level))
    except (InvalidOperation, TypeError, ValueError):
        raise ValidationError(f"{field_name}: уровень топлива должен быть числом.")

    if not fuel_level.is_finite() or fuel_level < 0 or fuel_level > 100:
        raise ValidationError(
            f"{field_name}: уровень топлива должен быть от 0 до 100 процентов."
        )

    return fuel_level


def _get_contract_for_update(contract_id):
    _validate_contract_id(contract_id)

    contract = (
        RentalContract.objects.select_for_update()
        .select_related("customer", "vehicle", "tariff")
        .filter(pk=contract_id)
        .first()
    )
    if contract is None:
        raise RentalContract.DoesNotExist(f"Договор с id={contract_id} не найден.")

    return contract


def _get_contract_rate(contract, *, snapshot_field, tariff_field):
    snapshot_rate = getattr(contract, snapshot_field)
    if snapshot_rate is not None:
        return snapshot_rate

    return getattr(contract.tariff, tariff_field)


def _money(value):
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _calculate_return_breakdown(
    *,
    contract,
    issue,
    returned_at,
    fuel_level_at_return,
    damage_charges,
    contract_services,
):
    service_lines = [
        ServiceLine(
            name=item.service_name,
            billing_type=item.billing_type,
            unit_price=item.unit_price,
            quantity=item.quantity,
        )
        for item in contract_services
    ]

    return calculate_rental_cost(
        rental_start_at=issue.issued_at,
        rental_end_at=returned_at,
        planned_return_at=contract.ends_at,
        daily_rate=_get_contract_rate(
            contract,
            snapshot_field="tariff_daily_rate",
            tariff_field="daily_rate",
        ),
        hourly_rate=_get_contract_rate(
            contract,
            snapshot_field="tariff_hourly_rate",
            tariff_field="hourly_rate",
        ),
        late_fee_per_hour=_get_contract_rate(
            contract,
            snapshot_field="tariff_late_fee_per_hour",
            tariff_field="late_fee_per_hour",
        ),
        services=service_lines,
        issue_fuel_level=issue.fuel_level_at_issue,
        return_fuel_level=fuel_level_at_return,
        fuel_fee_per_percent=_get_contract_rate(
            contract,
            snapshot_field="tariff_fuel_fee_per_percent",
            tariff_field="fuel_fee_per_percent",
        ),
        damage_charges=damage_charges,
        discount_amount=contract.discount_amount,
    )


def _create_service_charges(*, contract, contract_services, service_days):
    for item in contract_services:
        billing_period = service_days if item.billing_type == "per_day" else 1
        item.total_amount = _money(
            item.unit_price * item.quantity * Decimal(billing_period)
        )
        item.save(update_fields=["total_amount"])

        ContractCharge.objects.create(
            contract=contract,
            contract_service=item,
            charge_type=ContractCharge.ChargeType.SERVICE,
            description=f"Услуга: {item.service_name}",
            quantity=item.quantity,
            unit_price=item.unit_price,
            amount=item.total_amount,
        )


def _create_additional_charges(*, contract, breakdown, condition_notes):
    if breakdown.late_fee_amount > 0:
        ContractCharge.objects.create(
            contract=contract,
            charge_type=ContractCharge.ChargeType.LATE_FEE,
            description="Штраф за просрочку возврата",
            quantity=Decimal(breakdown.late_hours),
            unit_price=_get_contract_rate(
                contract,
                snapshot_field="tariff_late_fee_per_hour",
                tariff_field="late_fee_per_hour",
            ),
            amount=breakdown.late_fee_amount,
        )

    if breakdown.fuel_fee_amount > 0:
        ContractCharge.objects.create(
            contract=contract,
            charge_type=ContractCharge.ChargeType.FUEL,
            description="Недостача топлива",
            quantity=breakdown.fuel_shortage_percent,
            unit_price=_get_contract_rate(
                contract,
                snapshot_field="tariff_fuel_fee_per_percent",
                tariff_field="fuel_fee_per_percent",
            ),
            amount=breakdown.fuel_fee_amount,
        )

    if breakdown.damage_charges > 0:
        ContractCharge.objects.create(
            contract=contract,
            charge_type=ContractCharge.ChargeType.DAMAGE,
            description=condition_notes or "Начисление за повреждение",
            quantity=Decimal("1.00"),
            unit_price=breakdown.damage_charges,
            amount=breakdown.damage_charges,
        )


def record_issue(
    *,
    contract_id,
    mileage_at_issue,
    fuel_level_at_issue,
    issued_at=None,
    condition_notes="",
    actor=None,
):
    if issued_at is None:
        issued_at = timezone.now()

    _validate_timestamp(issued_at, field_name="Время выдачи")
    fuel_level_at_issue = _validate_readings(
        mileage=mileage_at_issue,
        fuel_level=fuel_level_at_issue,
        field_name="Выдача",
    )

    if not isinstance(condition_notes, str):
        raise ValidationError("Замечания должны быть текстом.")

    with transaction.atomic():
        contract = _get_contract_for_update(contract_id)

        if contract.status != RentalContract.Status.CONFIRMED:
            raise ValidationError(
                "Выдать можно только автомобиль по подтверждённому договору."
            )

        license_valid_from = timezone.localtime(contract.starts_at).date()
        license_valid_through = timezone.localtime(contract.ends_at).date()
        if not contract.customer.profile.driving_license_covers(
            license_valid_from,
            license_valid_through,
        ):
            raise ValidationError(
                "Водительское удостоверение должно действовать в течение всего срока аренды."
            )

        if RentalIssue.objects.filter(contract=contract).exists():
            raise ValidationError("Для этого договора выдача уже записана.")

        vehicle = Vehicle.objects.select_for_update().get(pk=contract.vehicle_id)

        previous_values = {
            "contract_status": contract.status,
            "vehicle_status": vehicle.status,
            "vehicle_mileage": vehicle.mileage,
            "vehicle_fuel_level": str(vehicle.fuel_level),
        }

        unreturned_rental = (
            RentalContract.objects.filter(
                vehicle_id=vehicle.pk,
                status__in=(
                    RentalContract.Status.CONFIRMED,
                    RentalContract.Status.IN_RENT,
                ),
            )
            .exclude(pk=contract.pk)
            .filter(
                models.Q(status=RentalContract.Status.IN_RENT)
                | models.Q(issue_record__isnull=False)
            )
            .filter(return_record__isnull=True)
            .exists()
        )
        if unreturned_rental:
            raise ValidationError(
                "Автомобиль не может быть выдан: предыдущая аренда ещё не завершена "
                "и фактический возврат не оформлен."
            )

        if vehicle.status != Vehicle.Status.READY:
            raise ValidationError("Автомобиль не готов к выдаче.")

        if mileage_at_issue < vehicle.mileage:
            raise ValidationError(
                "Пробег при выдаче не может быть меньше сохранённого пробега."
            )

        issue = RentalIssue.objects.create(
            contract=contract,
            issued_at=issued_at,
            mileage_at_issue=mileage_at_issue,
            fuel_level_at_issue=fuel_level_at_issue,
            condition_notes=condition_notes,
        )

        contract.status = RentalContract.Status.IN_RENT
        contract.save(update_fields=["status"])

        vehicle.mileage = mileage_at_issue
        vehicle.fuel_level = fuel_level_at_issue
        vehicle.save(update_fields=["mileage", "fuel_level"])

        ContractEvent.objects.create(
            contract=contract,
            event_type=ContractEvent.EventType.ISSUED,
            description="Зафиксированы время выдачи, пробег и уровень топлива.",
        )

        record_action(
            action=AuditEntry.Action.VEHICLE_ISSUED,
            object_type="rental_contract",
            object_id=contract.pk,
            object_label=f"Выдача по договору №{contract.pk}",
            actor=actor,
            previous_values=previous_values,
            new_values={
                "contract_status": contract.status,
                "vehicle_status": vehicle.status,
                "vehicle_mileage": vehicle.mileage,
                "vehicle_fuel_level": str(vehicle.fuel_level),
                "issued_at": issue.issued_at.isoformat(),
            },
        )
        notify_contract_customer(
            contract=contract,
            event_type=Notification.EventType.VEHICLE_ISSUED,
            title="Автомобиль выдан",
            message=f"Автомобиль по договору №{contract.pk} передан клиенту.",
        )

        return issue


def record_return(
    *,
    contract_id,
    mileage_at_return,
    fuel_level_at_return,
    returned_at=None,
    damage_charges=Decimal("0.00"),
    needs_maintenance=False,
    condition_notes="",
    actor=None,
):
    if returned_at is None:
        returned_at = timezone.now()

    _validate_timestamp(returned_at, field_name="Время возврата")
    fuel_level_at_return = _validate_readings(
        mileage=mileage_at_return,
        fuel_level=fuel_level_at_return,
        field_name="Возврат",
    )

    if not isinstance(needs_maintenance, bool):
        raise ValidationError("Признак обслуживания должен быть True или False.")

    if not isinstance(condition_notes, str):
        raise ValidationError("Замечания должны быть текстом.")

    with transaction.atomic():
        contract = _get_contract_for_update(contract_id)

        if contract.status != RentalContract.Status.IN_RENT:
            raise ValidationError(
                "Закрыть можно только договор со статусом «в аренде»."
            )

        issue = (
            RentalIssue.objects.select_for_update().filter(contract=contract).first()
        )
        if issue is None:
            raise ValidationError("Нельзя закрыть договор без записи о выдаче.")

        if RentalReturn.objects.filter(contract=contract).exists():
            raise ValidationError("Для этого договора возврат уже записан.")

        if returned_at <= issue.issued_at:
            raise ValidationError("Время возврата должно быть позже времени выдачи.")

        if mileage_at_return < issue.mileage_at_issue:
            raise ValidationError(
                "Пробег при возврате не может быть меньше пробега при выдаче."
            )

        vehicle = Vehicle.objects.select_for_update().get(pk=contract.vehicle_id)

        previous_values = {
            "contract_status": contract.status,
            "vehicle_status": vehicle.status,
            "vehicle_mileage": vehicle.mileage,
            "vehicle_fuel_level": str(vehicle.fuel_level),
        }

        if mileage_at_return < vehicle.mileage:
            raise ValidationError(
                "Пробег при возврате не может быть меньше сохранённого пробега."
            )

        contract_services = list(contract.service_items.select_for_update())
        breakdown = _calculate_return_breakdown(
            contract=contract,
            issue=issue,
            returned_at=returned_at,
            fuel_level_at_return=fuel_level_at_return,
            damage_charges=damage_charges,
            contract_services=contract_services,
        )
        _create_service_charges(
            contract=contract,
            contract_services=contract_services,
            service_days=breakdown.service_days,
        )
        _create_additional_charges(
            contract=contract,
            breakdown=breakdown,
            condition_notes=condition_notes,
        )

        rental_return = RentalReturn.objects.create(
            contract=contract,
            returned_at=returned_at,
            mileage_at_return=mileage_at_return,
            fuel_level_at_return=fuel_level_at_return,
            needs_maintenance=needs_maintenance,
            condition_notes=condition_notes,
            late_hours=breakdown.late_hours,
            fuel_shortage_percent=breakdown.fuel_shortage_percent,
            base_rent_amount=breakdown.base_rent_amount,
            services_amount=breakdown.services_amount,
            late_fee_amount=breakdown.late_fee_amount,
            fuel_fee_amount=breakdown.fuel_fee_amount,
            damage_charges=breakdown.damage_charges,
            penalties_amount=breakdown.penalties_amount,
            discount_amount=breakdown.discount_amount,
            final_amount=breakdown.total_amount,
        )

        vehicle.mileage = mileage_at_return
        vehicle.fuel_level = fuel_level_at_return
        vehicle.status = (
            Vehicle.Status.MAINTENANCE if needs_maintenance else Vehicle.Status.READY
        )
        vehicle.save(update_fields=["mileage", "fuel_level", "status"])

        contract.status = RentalContract.Status.CLOSED
        contract.save(update_fields=["status"])

        ContractEvent.objects.create(
            contract=contract,
            event_type=ContractEvent.EventType.RETURNED,
            description="Сохранены фактические данные и расчёт возврата.",
        )
        ContractEvent.objects.create(
            contract=contract,
            event_type=ContractEvent.EventType.CLOSED,
            description=f"Договор закрыт. Итоговая сумма: {breakdown.total_amount}.",
        )

        record_action(
            action=AuditEntry.Action.VEHICLE_RETURNED,
            object_type="rental_contract",
            object_id=contract.pk,
            object_label=f"Возврат по договору №{contract.pk}",
            actor=actor,
            previous_values=previous_values,
            new_values={
                "contract_status": contract.status,
                "vehicle_status": vehicle.status,
                "vehicle_mileage": vehicle.mileage,
                "vehicle_fuel_level": str(vehicle.fuel_level),
                "returned_at": rental_return.returned_at.isoformat(),
                "final_amount": str(rental_return.final_amount),
            },
        )
        notify_contract_customer(
            contract=contract,
            event_type=Notification.EventType.CONTRACT_CLOSED,
            title="Договор закрыт",
            message=f"Возврат автомобиля по договору №{contract.pk} оформлен.",
        )

        return rental_return


def get_contract_history(*, contract_id):
    _validate_contract_id(contract_id)

    contract_exists = RentalContract.objects.filter(pk=contract_id).exists()
    if not contract_exists:
        raise RentalContract.DoesNotExist(f"Договор с id={contract_id} не найден.")

    return ContractEvent.objects.filter(contract_id=contract_id).order_by(
        "created_at", "pk"
    )
