from datetime import datetime, time, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import UserProfile
from apps.audit.models import AuditEntry
from apps.audit.services import record_action
from apps.contracts.models import (
    AdditionalService,
    ContractService,
    RentalContract,
)
from apps.contracts.services import create_rental_contract
from apps.fleet.models import Tariff, Vehicle
from apps.returns.services import record_issue, record_return

User = get_user_model()


class Command(BaseCommand):
    help = "Создаёт актуальный демонстрационный набор данных RentUp."

    DEMO_PASSWORD = "RentUp-Demo-2026!"

    @transaction.atomic
    def handle(self, *args, **options):
        today = timezone.localdate()
        accounts = self._create_accounts(today)
        schedule_date = self._get_schedule_date(today)
        tariffs = self._create_tariffs()
        vehicles = self._create_vehicles(tariffs)
        services = self._create_services()

        completed_created = self._create_completed_contracts(
            today=schedule_date,
            customers=(accounts["customer-1"], accounts["customer-2"]),
            employee=accounts["employee-1"],
            vehicles=vehicles,
            services=services,
        )
        active_created = self._create_active_contracts(
            today=schedule_date,
            customers=(accounts["customer-1"], accounts["customer-2"]),
            employee=accounts["employee-1"],
            vehicles=vehicles,
        )
        future_created = self._create_future_contracts(
            today=schedule_date,
            customers=(accounts["customer-1"], accounts["customer-2"]),
            vehicles=vehicles,
        )
        self._create_account_audit(accounts)

        self.stdout.write(
            self.style.SUCCESS(
                "Демонстрационный набор готов. "
                f"Активных демо-аккаунтов: {len(accounts)}, "
                f"автомобилей: {Vehicle.objects.filter(vin__startswith='DEMO').count()}, "
                f"закрытых договоров создано: {completed_created}, "
                f"договоров в аренде создано: {active_created}, "
                f"будущих договоров создано: {future_created}, "
                f"записей журнала: "
                f"{AuditEntry.objects.filter(object_label__startswith='Демо ').count()}."
            )
        )
        self.stdout.write(
            "Пароль для всех демо-аккаунтов: "
            f"{self.DEMO_PASSWORD}"
        )

    def _get_schedule_date(self, fallback):
        first_demo_contract = (
            RentalContract.objects.filter(
                vehicle__vin__startswith="DEMO",
                created_by__username="employee-1",
            )
            .order_by("created_at", "pk")
            .values_list("created_at", flat=True)
            .first()
        )
        if first_demo_contract is None:
            return fallback
        return timezone.localtime(first_demo_contract).date()

    def _create_accounts(self, today):
        account_specs = (
            (
                "admin-1",
                "Ирина",
                "Администраторова",
                "admin",
                "administrator",
                True,
                True,
            ),
            (
                "manager-1",
                "Максим",
                "Руководителев",
                "manager",
                "manager",
                False,
                False,
            ),
            (
                "employee-1",
                "Елена",
                "Сотрудникова",
                "employee",
                "employee",
                False,
                True,
            ),
            (
                "customer-1",
                "Анна",
                "Клиентова",
                "customer",
                "customer",
                False,
                False,
            ),
            (
                "customer-2",
                "Дмитрий",
                "Клиентов",
                "customer",
                "customer",
                False,
                False,
            ),
        )
        accounts = {}
        for username, first_name, last_name, kind, role, is_superuser, is_staff in account_specs:
            user, created = User.objects.get_or_create(
                username=username,
                defaults={
                    "first_name": first_name,
                    "last_name": last_name,
                    "email": f"{username}@example.test",
                },
            )
            user.first_name = first_name
            user.last_name = last_name
            user.email = f"{username}@example.test"
            user.is_active = True
            user.is_superuser = is_superuser
            user.is_staff = is_staff
            user.set_password(self.DEMO_PASSWORD)
            user.save()

            profile, _ = UserProfile.objects.get_or_create(user=user)
            profile.role = role
            profile.verification_status = (
                UserProfile.VerificationStatus.APPROVED
                if kind == "customer"
                else UserProfile.VerificationStatus.APPROVED
            )
            profile.phone = (
                f"+7 900 000-{username[-1]}{username[-1]}-{username[-1]}{username[-1]}"
            )
            if kind == "customer":
                profile.document_type = "DEMO"
                profile.document_number = f"DEMO-CLIENT-{username[-1]}"
                profile.driving_license_number = f"DEMO-LICENSE-{username[-1]}"
                profile.driving_license_valid_from = today - timedelta(days=3650)
                profile.driving_license_expires_on = today + timedelta(days=365 * 5)
            else:
                profile.document_type = ""
                profile.document_number = ""
                profile.driving_license_number = ""
                profile.driving_license_valid_from = None
                profile.driving_license_expires_on = None
            profile.save()
            accounts[username] = user
        return accounts

    def _create_tariffs(self):
        specs = {
            "economy": ("Демо Эконом", "2900.00", "150.00"),
            "comfort": ("Демо Комфорт", "4600.00", "220.00"),
            "crossover": ("Демо Кроссовер", "6800.00", "310.00"),
            "suv": ("Демо Внедорожник", "9200.00", "420.00"),
        }
        tariffs = {}
        for vehicle_class, (name, daily, hourly) in specs.items():
            tariff, _ = Tariff.objects.get_or_create(
                name=name,
                vehicle_class=vehicle_class,
                defaults={
                    "daily_rate": Decimal(daily),
                    "hourly_rate": Decimal(hourly),
                    "late_fee_per_hour": Decimal("450.00"),
                    "fuel_fee_per_percent": Decimal("60.00"),
                    "is_active": True,
                },
            )
            tariff.daily_rate = Decimal(daily)
            tariff.hourly_rate = Decimal(hourly)
            tariff.late_fee_per_hour = Decimal("450.00")
            tariff.fuel_fee_per_percent = Decimal("60.00")
            tariff.is_active = True
            tariff.save()
            tariffs[vehicle_class] = tariff
        return tariffs

    def _create_vehicles(self, tariffs):
        model_specs = (
            ("economy", ("ВАЗ", "Lada Granta"), ("Лада", "Vesta")),
            ("comfort", ("Hyundai", "Solaris"), ("Kia", "Rio")),
            ("crossover", ("Chery", "Tiggo 7"), ("Haval", "Jolion")),
            ("suv", ("Toyota", "RAV4"), ("Volkswagen", "Tiguan")),
        )
        vehicles = []
        class_counts = {"economy": 12, "comfort": 12, "crossover": 10, "suv": 6}
        index = 1
        for vehicle_class, pairs in (
            ("economy", model_specs[0][1:]),
            ("comfort", model_specs[1][1:]),
            ("crossover", model_specs[2][1:]),
            ("suv", model_specs[3][1:]),
        ):
            count = class_counts[vehicle_class]
            pair_values = (
                model_specs[["economy", "comfort", "crossover", "suv"].index(vehicle_class)][1:]
            )
            make_models = [pair for pair in pair_values]
            for offset in range(count):
                make, model = make_models[offset % len(make_models)]
                if vehicle_class == "economy" and offset == 0:
                    make, model = ("ВАЗ", "Lada Granta")
                elif vehicle_class == "economy" and offset > 0:
                    make, model = (("ВАЗ", "Lada Granta"), ("Лада", "Vesta"))[offset % 2]
                if index <= 34:
                    status = Vehicle.Status.READY
                elif index <= 37:
                    status = Vehicle.Status.MAINTENANCE
                else:
                    status = Vehicle.Status.ARCHIVED

                vehicle, _ = Vehicle.objects.get_or_create(
                    vin=f"DEMO{index:013d}",
                    defaults={
                        "registration_number": f"DEMO-{index:03d}",
                        "make": make,
                        "model": model,
                        "vehicle_class": vehicle_class,
                        "tariff": tariffs[vehicle_class],
                        "mileage": 9000 + index * 137,
                        "fuel_level": Decimal("85.00"),
                        "status": status,
                    },
                )
                vehicle.registration_number = f"DEMO-{index:03d}"
                vehicle.make = make
                vehicle.model = model
                vehicle.vehicle_class = vehicle_class
                vehicle.tariff = tariffs[vehicle_class]
                vehicle.status = status
                vehicle.save()
                vehicles.append(vehicle)
                index += 1
        return vehicles

    def _create_services(self):
        specs = (
            ("Демо GPS навигатор", AdditionalService.BillingType.PER_DAY, "180.00"),
            ("Демо детское кресло", AdditionalService.BillingType.PER_CONTRACT, "650.00"),
            ("Демо дополнительный водитель", AdditionalService.BillingType.PER_CONTRACT, "900.00"),
            ("Демо страховка драйвера", AdditionalService.BillingType.PER_DAY, "350.00"),
            ("Демо мойка после аренды", AdditionalService.BillingType.PER_CONTRACT, "1200.00"),
        )
        services = []
        for name, billing_type, price in specs:
            service, _ = AdditionalService.objects.get_or_create(
                name=name,
                defaults={
                    "description": "Демонстрационная дополнительная услуга.",
                    "billing_type": billing_type,
                    "price": Decimal(price),
                    "is_active": True,
                },
            )
            service.description = "Демонстрационная дополнительная услуга."
            service.billing_type = billing_type
            service.price = Decimal(price)
            service.is_active = True
            service.save()
            services.append(service)
        return services

    def _create_completed_contracts(
        self,
        *,
        today,
        customers,
        employee,
        vehicles,
        services,
    ):
        created_count = 0
        for index, vehicle in enumerate(vehicles[:20]):
            customer = customers[index % len(customers)]
            start_date = today - timedelta(days=30 + index * 13)
            starts_at = timezone.make_aware(datetime.combine(start_date, time(9, 0)))
            duration_hours = (24, 48, 72, 96)[index % 4]
            ends_at = starts_at + timedelta(hours=duration_hours)
            if RentalContract.objects.filter(
                customer=customer,
                vehicle=vehicle,
                starts_at=starts_at,
                ends_at=ends_at,
            ).exists():
                continue

            vehicle.refresh_from_db()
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
                    deposit=Decimal("5000.00"),
                    discount_amount=Decimal("300.00") if index % 4 == 0 else Decimal("0.00"),
                    estimated_amount=Decimal("5000.00") + vehicle.tariff.daily_rate,
                    created_by=employee,
                )
                record_action(
                    action=AuditEntry.Action.CONTRACT_CREATED,
                    object_type="rental_contract",
                    object_id=contract.pk,
                    object_label=f"Демо договор №{contract.pk}",
                    actor=employee,
                    new_values={
                        "customer": customer.username,
                        "vehicle": vehicle.registration_number,
                        "status": contract.status,
                    },
                )

                if index % 3 == 0:
                    service = services[index % len(services)]
                    ContractService.objects.create(
                        contract=contract,
                        service=service,
                        service_name=service.name,
                        billing_type=service.billing_type,
                        unit_price=service.price,
                        quantity=Decimal("1.00"),
                        total_amount=service.price,
                    )

                record_issue(
                    contract_id=contract.pk,
                    issued_at=starts_at,
                    mileage_at_issue=vehicle.mileage,
                    fuel_level_at_issue=vehicle.fuel_level,
                    condition_notes="Демонстрационная выдача.",
                    actor=employee,
                )
                record_return(
                    contract_id=contract.pk,
                    returned_at=ends_at + timedelta(hours=index % 3),
                    mileage_at_return=vehicle.mileage + 80 + index,
                    fuel_level_at_return=Decimal("75.00"),
                    damage_charges=(
                        Decimal("1200.00") if index == 7 else Decimal("0.00")
                    ),
                    needs_maintenance=(index == 13),
                    condition_notes="Демонстрационный возврат.",
                    actor=employee,
                )
            created_count += 1
        return created_count

    def _create_active_contracts(
        self,
        *,
        today,
        customers,
        employee,
        vehicles,
    ):
        created_count = 0
        for index, vehicle in enumerate(vehicles[20:24]):
            customer = customers[index % len(customers)]
            starts_at = timezone.make_aware(
                datetime.combine(today - timedelta(days=1 + index), time(10, 0))
            )
            ends_at = starts_at + timedelta(days=3 + index)
            if RentalContract.objects.filter(
                customer=customer,
                vehicle=vehicle,
                starts_at=starts_at,
                ends_at=ends_at,
            ).exists():
                continue

            vehicle.status = Vehicle.Status.READY
            vehicle.save(update_fields=["status"])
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
                deposit=Decimal("5000.00"),
                estimated_amount=vehicle.tariff.daily_rate * Decimal(3),
                created_by=employee,
            )
            record_action(
                action=AuditEntry.Action.CONTRACT_CREATED,
                object_type="rental_contract",
                object_id=contract.pk,
                object_label=f"Демо договор №{contract.pk}",
                actor=employee,
            )
            record_issue(
                contract_id=contract.pk,
                issued_at=starts_at,
                mileage_at_issue=vehicle.mileage,
                fuel_level_at_issue=Decimal("90.00"),
                condition_notes="Автомобиль выдан в рамках демо-аренды.",
                actor=employee,
            )
            created_count += 1
        return created_count

    def _create_future_contracts(self, *, today, customers, vehicles):
        created_count = 0
        for index, vehicle in enumerate(vehicles[24:32]):
            customer = customers[index % len(customers)]
            starts_at = timezone.make_aware(
                datetime.combine(today + timedelta(days=3 + index * 2), time(10, 0))
            )
            ends_at = starts_at + timedelta(days=2)
            if RentalContract.objects.filter(
                customer=customer,
                vehicle=vehicle,
                starts_at=starts_at,
                ends_at=ends_at,
            ).exists():
                continue

            create_rental_contract(
                customer_id=customer.pk,
                vehicle_id=vehicle.pk,
                starts_at=starts_at,
                ends_at=ends_at,
                deposit="5000.00",
            )
            created_count += 1
        return created_count

    def _create_account_audit(self, accounts):
        employee = accounts["employee-1"]
        for username in ("manager-1", "employee-1", "customer-1", "customer-2"):
            user = accounts[username]
            if AuditEntry.objects.filter(
                action=AuditEntry.Action.LOGIN_SUCCESS,
                object_type="user",
                object_id=user.pk,
                object_label=f"Демо вход: {username}",
            ).exists():
                continue
            record_action(
                action=AuditEntry.Action.LOGIN_SUCCESS,
                object_type="user",
                object_id=user.pk,
                object_label=f"Демо вход: {username}",
                actor=user,
                new_values={"role": user.profile.role, "demo": True},
            )
