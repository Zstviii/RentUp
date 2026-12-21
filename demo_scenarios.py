from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.utils import timezone

from apps.accounts.models import UserProfile
from apps.contracts.models import AdditionalService, RentalContract
from apps.contracts.services import ServiceSelection, create_rental_contract
from apps.fleet.models import Tariff, Vehicle
from apps.returns.services import (
    get_contract_history,
    record_issue,
    record_return,
)

User = get_user_model()


def prepare_demo_data(first_start):
    customer, created = User.objects.get_or_create(
        username="demo-scenario-customer",
        defaults={
            "first_name": "Демо",
            "last_name": "Клиент",
            "email": "demo@example.com",
        },
    )
    if created:
        customer.set_unusable_password()
        customer.save(update_fields=("password",))
    profile, _ = UserProfile.objects.get_or_create(user=customer)
    profile.role = UserProfile.Role.CUSTOMER
    profile.verification_status = UserProfile.VerificationStatus.APPROVED
    profile.phone = "+70000000001"
    profile.document_type = "DEMO"
    profile.document_number = "DEMO-SCENARIO-CLIENT"
    profile.driving_license_number = "DEMO-SCENARIO-LICENSE"
    profile.driving_license_valid_from = first_start.date() - timedelta(days=3650)
    profile.driving_license_expires_on = first_start.date() + timedelta(days=365)
    profile.save(
        update_fields=(
            "role",
            "verification_status",
            "phone",
            "document_type",
            "document_number",
            "driving_license_number",
            "driving_license_valid_from",
            "driving_license_expires_on",
        )
    )

    tariff, _ = Tariff.objects.get_or_create(
        name="Демо тариф сценариев",
        vehicle_class="demo",
        defaults={
            "daily_rate": Decimal("3500.00"),
            "hourly_rate": Decimal("150.00"),
            "late_fee_per_hour": Decimal("300.00"),
            "fuel_fee_per_percent": Decimal("50.00"),
        },
    )

    tariff.daily_rate = Decimal("3500.00")
    tariff.hourly_rate = Decimal("150.00")
    tariff.late_fee_per_hour = Decimal("300.00")
    tariff.fuel_fee_per_percent = Decimal("50.00")
    tariff.is_active = True
    tariff.save()

    vehicle, _ = Vehicle.objects.get_or_create(
        vin="DEMO0000000000009",
        defaults={
            "registration_number": "Т009ТТ43",
            "make": "Демо",
            "model": "Автомобиль",
            "vehicle_class": "demo",
            "tariff": tariff,
            "mileage": 0,
            "fuel_level": Decimal("100.00"),
        },
    )

    has_open_contract = RentalContract.objects.filter(
        vehicle=vehicle,
        status__in=(
            RentalContract.Status.CONFIRMED,
            RentalContract.Status.IN_RENT,
        ),
    ).exists()

    if has_open_contract:
        raise RuntimeError("У демонстрационного автомобиля уже есть открытый договор.")

    vehicle.tariff = tariff
    vehicle.vehicle_class = "demo"
    vehicle.status = Vehicle.Status.READY
    vehicle.save(update_fields=["tariff", "vehicle_class", "status"])

    child_seat, _ = AdditionalService.objects.update_or_create(
        name="Демо детское кресло",
        defaults={
            "description": "Демонстрационная услуга на договор",
            "billing_type": AdditionalService.BillingType.PER_CONTRACT,
            "price": Decimal("500.00"),
            "is_active": True,
        },
    )
    gps, _ = AdditionalService.objects.update_or_create(
        name="Демо GPS",
        defaults={
            "description": "Демонстрационная услуга за сутки",
            "billing_type": AdditionalService.BillingType.PER_DAY,
            "price": Decimal("100.00"),
            "is_active": True,
        },
    )

    return customer, vehicle, child_seat, gps


def run_scenarios():
    now = timezone.localtime().replace(second=0, microsecond=0)
    completed_runs = (
        RentalContract.objects.filter(vehicle__vin="DEMO0000000000009").count() // 2
    )
    first_start = now + timedelta(days=2 + completed_runs * 3)

    customer, vehicle, child_seat, gps = prepare_demo_data(first_start)

    first_end = first_start + timedelta(hours=25)
    first_contract = create_rental_contract(
        customer_id=customer.pk,
        vehicle_id=vehicle.pk,
        starts_at=first_start,
        ends_at=first_end,
        deposit="5000.00",
        discount_amount=Decimal("200.00"),
        services=[
            ServiceSelection(service_id=child_seat.pk),
            ServiceSelection(service_id=gps.pk),
        ],
    )

    issue_mileage = vehicle.mileage
    record_issue(
        contract_id=first_contract.pk,
        issued_at=first_start,
        mileage_at_issue=issue_mileage,
        fuel_level_at_issue=Decimal("80.00"),
        condition_notes="Демонстрационная выдача",
    )

    first_return = record_return(
        contract_id=first_contract.pk,
        returned_at=first_end + timedelta(minutes=45),
        mileage_at_return=issue_mileage + 100,
        fuel_level_at_return=Decimal("70.00"),
        condition_notes="Демонстрационный возврат",
    )

    assert first_return.final_amount == Decimal("5100.00")
    assert first_contract.service_items.count() == 2
    assert first_contract.charges.count() == 4

    print("Сценарий 1")
    print("Договор:", first_contract.pk)
    print("Итог:", first_return.final_amount)
    print(
        "Начисления:",
        [
            (charge.description, charge.amount)
            for charge in first_contract.charges.order_by("pk")
        ],
    )
    print(
        "История:",
        [
            event.get_event_type_display()
            for event in get_contract_history(contract_id=first_contract.pk)
        ],
    )

    second_start = first_return.returned_at + timedelta(days=1)
    second_end = second_start + timedelta(hours=24)
    second_contract = create_rental_contract(
        customer_id=customer.pk,
        vehicle_id=vehicle.pk,
        starts_at=second_start,
        ends_at=second_end,
    )

    vehicle.refresh_from_db()
    second_issue_mileage = vehicle.mileage

    record_issue(
        contract_id=second_contract.pk,
        issued_at=second_start,
        mileage_at_issue=second_issue_mileage,
        fuel_level_at_issue=Decimal("70.00"),
        condition_notes="Вторая демонстрационная выдача",
    )

    second_return = record_return(
        contract_id=second_contract.pk,
        returned_at=second_end,
        mileage_at_return=second_issue_mileage + 50,
        fuel_level_at_return=Decimal("70.00"),
        needs_maintenance=True,
        condition_notes="Требуется обслуживание",
    )

    count_before_attempt = RentalContract.objects.count()

    try:
        create_rental_contract(
            customer_id=customer.pk,
            vehicle_id=vehicle.pk,
            starts_at=second_end + timedelta(days=1),
            ends_at=second_end + timedelta(days=2),
        )
    except ValidationError as error:
        print("Новый договор отклонён:", error)
    else:
        raise AssertionError("Автомобиль на обслуживании получил новый договор.")

    count_after_attempt = RentalContract.objects.count()
    assert count_before_attempt == count_after_attempt

    vehicle.refresh_from_db()
    second_contract.refresh_from_db()
    print("Сценарий 2")
    print("Договор:", second_contract.pk, second_contract.status)
    print("Итог:", second_return.final_amount)
    print("Состояние автомобиля:", vehicle.status)
    print("Договоров до и после отказа:", count_before_attempt, count_after_attempt)


run_scenarios()
