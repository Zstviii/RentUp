from datetime import datetime, time, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import UserProfile
from apps.audit.models import AuditEntry
from apps.audit.services import record_action
from apps.contracts.models import AdditionalService, ContractService, RentalContract
from apps.contracts.pricing import ServiceLine, calculate_rental_cost
from apps.contracts.services import (
    available_vehicles_for_period,
    create_rental_contract,
)
from apps.fleet.models import Tariff, Vehicle
from apps.returns.services import record_issue, record_return

User = get_user_model()


class Command(BaseCommand):
    help = "Создаёт безопасные демонстрационные данные RentUp."

    def handle(self, *args, **options):
        today = timezone.localdate()
        tariffs = self._create_tariffs()
        vehicles = self._create_vehicles(tariffs)
        customers = self._create_customers(today)
        services = self._create_services()

        completed_created = self._create_completed_contracts(
            today=today,
            customers=customers,
            vehicles=vehicles,
            services=services,
        )
        active_created = self._create_future_contracts(
            today=today,
            customers=customers,
        )

        self.stdout.write(
            self.style.SUCCESS(
                "Демонстрационные данные готовы. "
                f"Клиентов: {UserProfile.objects.filter(document_type='DEMO').count()}, "
                f"автомобилей: {Vehicle.objects.filter(vin__startswith='DEMO').count()}, "
                f"закрытых договоров создано: {completed_created}, "
                f"активных договоров создано: {active_created}, "
                f"записей журнала: "
                f"{AuditEntry.objects.filter(object_label__startswith='Демо ').count()}."
            )
        )

    def _create_tariffs(self):
        rates = {
            "economy": ("Эконом", "3200.00", "160.00"),
            "comfort": ("Комфорт", "5100.00", "230.00"),
            "crossover": ("Кроссовер", "7400.00", "320.00"),
        }
        tariffs = {}
        for vehicle_class, (label, daily_rate, hourly_rate) in rates.items():
            tariff, _ = Tariff.objects.get_or_create(
                name=f"Демо {label}",
                vehicle_class=vehicle_class,
                defaults={
                    "daily_rate": Decimal(daily_rate),
                    "hourly_rate": Decimal(hourly_rate),
                    "late_fee_per_hour": Decimal("350.00"),
                    "fuel_fee_per_percent": Decimal("55.00"),
                    "is_active": True,
                },
            )
            tariffs[vehicle_class] = tariff
        return tariffs

    def _create_vehicles(self, tariffs):
        vehicles = []
        makes = ("Лада", "Кама", "Волга", "Заря")
        for index in range(12):
            vehicle_class = ("economy", "comfort", "crossover")[index // 4]
            vehicle, _ = Vehicle.objects.get_or_create(
                vin=f"DEMO000000000{index + 1:04d}",
                defaults={
                    "registration_number": f"DEMO-{index + 1:03d}",
                    "make": makes[index % len(makes)],
                    "model": f"Модель {index + 1:02d}",
                    "vehicle_class": vehicle_class,
                    "tariff": tariffs[vehicle_class],
                    "mileage": 12000 + index * 137,
                    "fuel_level": Decimal("85.00"),
                    "status": Vehicle.Status.READY,
                },
            )
            vehicles.append(vehicle)
        return vehicles

    def _create_customers(self, today):
        customers = []
        for index in range(42):
            document_number = f"DEMO-{index + 1:03d}"
            first_name = ("Алексей", "Мария", "Илья", "Ольга")[index % 4]
            last_name = f"Демо-клиент {index + 1:03d}"
            customer, created = User.objects.get_or_create(
                username=f"demo-customer-{index + 1:03d}",
                defaults={
                    "first_name": first_name,
                    "last_name": last_name,
                    "email": f"demo-{index + 1:03d}@example.test",
                },
            )
            if created:
                customer.set_unusable_password()
                customer.save(update_fields=("password",))
            license_expiry = (
                today - timedelta(days=30)
                if index < 12
                else today + timedelta(days=365 * 3)
            )
            profile, _ = UserProfile.objects.get_or_create(user=customer)
            profile.role = UserProfile.Role.CUSTOMER
            profile.verification_status = UserProfile.VerificationStatus.APPROVED
            profile.phone = f"+7000000{index + 1:04d}"
            profile.document_type = "DEMO"
            profile.document_number = document_number
            profile.driving_license_number = f"DEMO-LIC-{index + 1:03d}"
            profile.driving_license_valid_from = today - timedelta(days=3650)
            profile.driving_license_expires_on = license_expiry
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
            UserProfile.objects.filter(pk=profile.pk).update(
                created_at=timezone.make_aware(
                    datetime.combine(
                        today - timedelta(days=index % 30),
                        time(12, 0),
                    )
                )
            )
            customers.append(customer)
        return customers

    def _create_services(self):
        additional_services = (
            ("Демо GPS", AdditionalService.BillingType.PER_DAY, Decimal("180.00")),
            (
                "Демо детское кресло",
                AdditionalService.BillingType.PER_CONTRACT,
                Decimal("650.00"),
            ),
        )
        services = []
        for name, billing_type, price in additional_services:
            service, _ = AdditionalService.objects.get_or_create(
                name=name,
                defaults={
                    "billing_type": billing_type,
                    "price": price,
                    "is_active": True,
                },
            )
            services.append(service)
        return services

    def _create_completed_contracts(self, *, today, customers, vehicles, services):
        created_count = 0
        for wave in (2, 1, 0):
            for vehicle_index, vehicle in enumerate(vehicles):
                client_index = (2 - wave) * 12 + vehicle_index
                customer = customers[client_index]
                if RentalContract.objects.filter(customer=customer).exists():
                    continue

                days_ago = 9 + wave * 58 + vehicle_index % 5
                start_date = today - timedelta(days=days_ago)
                starts_at = timezone.make_aware(
                    datetime.combine(start_date, time(9, 0))
                )
                duration_hours = (12, 24, 30, 48)[(vehicle_index + wave) % 4]
                ends_at = starts_at + timedelta(hours=duration_hours)
                selected_services = []
                if (vehicle_index + wave) % 3 == 0:
                    selected_services.append(services[(vehicle_index + wave) % 2])
                service_lines = [
                    ServiceLine(
                        name=service.name,
                        billing_type=service.billing_type,
                        unit_price=service.price,
                    )
                    for service in selected_services
                ]

                vehicle.refresh_from_db()
                return_mileage = vehicle.mileage + 40 + vehicle_index
                breakdown = calculate_rental_cost(
                    rental_start_at=starts_at,
                    rental_end_at=ends_at,
                    daily_rate=vehicle.tariff.daily_rate,
                    hourly_rate=vehicle.tariff.hourly_rate,
                    late_fee_per_hour=vehicle.tariff.late_fee_per_hour,
                    fuel_fee_per_percent=vehicle.tariff.fuel_fee_per_percent,
                    services=service_lines,
                )

                with transaction.atomic():
                    contract = RentalContract.objects.create(
                        customer=customer,
                        vehicle=vehicle,
                        tariff=vehicle.tariff,
                        tariff_daily_rate=vehicle.tariff.daily_rate,
                        tariff_hourly_rate=vehicle.tariff.hourly_rate,
                        tariff_late_fee_per_hour=vehicle.tariff.late_fee_per_hour,
                        tariff_fuel_fee_per_percent=vehicle.tariff.fuel_fee_per_percent,
                        starts_at=starts_at,
                        ends_at=ends_at,
                        status=RentalContract.Status.CONFIRMED,
                        estimated_amount=breakdown.total_amount,
                    )
                    record_action(
                        action=AuditEntry.Action.CONTRACT_CREATED,
                        object_type="rental_contract",
                        object_id=contract.pk,
                        object_label=f"Демо договор №{contract.pk}",
                        new_values={
                            "customer_id": customer.pk,
                            "vehicle_id": vehicle.pk,
                            "status": RentalContract.Status.CONFIRMED,
                            "estimated_amount": str(breakdown.total_amount),
                        },
                    )

                    for service in selected_services:
                        service_days = (
                            breakdown.service_days
                            if service.billing_type == AdditionalService.BillingType.PER_DAY
                            else 1
                        )
                        total_amount = service.price * Decimal(service_days)
                        ContractService.objects.create(
                            contract=contract,
                            service=service,
                            service_name=service.name,
                            billing_type=service.billing_type,
                            unit_price=service.price,
                            quantity=Decimal("1.00"),
                            total_amount=total_amount,
                        )

                    record_issue(
                        contract_id=contract.pk,
                        issued_at=starts_at,
                        mileage_at_issue=vehicle.mileage,
                        fuel_level_at_issue=vehicle.fuel_level,
                        condition_notes="Демонстрационная выдача",
                    )
                    record_return(
                        contract_id=contract.pk,
                        returned_at=ends_at,
                        mileage_at_return=return_mileage,
                        fuel_level_at_return=vehicle.fuel_level,
                        condition_notes="Демонстрационный возврат",
                    )
                created_count += 1
        return created_count

    def _create_future_contracts(self, *, today, customers):
        created_count = 0
        vehicle_classes = ("economy", "comfort", "crossover")
        for index in range(6):
            customer = customers[36 + index]
            if RentalContract.objects.filter(customer=customer).exists():
                continue
            starts_at = timezone.make_aware(
                datetime.combine(today + timedelta(days=2 + index * 2), time(10, 0))
            )
            ends_at = starts_at + timedelta(hours=24)
            vehicle = available_vehicles_for_period(
                starts_at=starts_at,
                ends_at=ends_at,
            ).filter(
                vehicle_class=vehicle_classes[index % len(vehicle_classes)]
            ).first()
            if vehicle is None:
                raise CommandError(
                    "Нет свободного демонстрационного автомобиля для договора."
                )
            create_rental_contract(
                customer_id=customer.pk,
                vehicle_id=vehicle.pk,
                starts_at=starts_at,
                ends_at=ends_at,
                deposit=Decimal("5000.00"),
            )
            created_count += 1
        return created_count
