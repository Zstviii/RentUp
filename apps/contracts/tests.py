from datetime import datetime, timedelta
from decimal import Decimal
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from types import SimpleNamespace
from unittest import skipUnless
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import IntegrityError, close_old_connections, connection, transaction
from zoneinfo import ZoneInfo

from django.core.exceptions import ValidationError
from django.test import SimpleTestCase, TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import UserProfile
from apps.audit.models import AuditEntry
from apps.contracts.forms import ContractFilterForm, RentalContractForm
from apps.contracts.models import AdditionalService, ContractCharge, RentalContract
from apps.contracts.pricing import ServiceLine, calculate_rental_cost
from apps.contracts.services import ServiceSelection, create_rental_contract
from apps.fleet.models import Tariff, Vehicle
from apps.returns.models import RentalIssue, RentalReturn
from apps.returns.services import record_issue, record_return


class RentalCostAlgorithmTests(SimpleTestCase):
    def setUp(self):
        self.start = datetime(
            2032,
            1,
            10,
            10,
            tzinfo=ZoneInfo("Europe/Kirov"),
        )

    def calculate(self, **overrides):
        values = {
            "rental_start_at": self.start,
            "rental_end_at": self.start + timedelta(hours=24),
            "daily_rate": Decimal("3500.00"),
            "hourly_rate": Decimal("150.00"),
        }
        values.update(overrides)
        return calculate_rental_cost(**values)

    def test_twenty_hours_are_charged_hourly(self):
        result = self.calculate(
            rental_end_at=self.start + timedelta(hours=20),
        )

        self.assertEqual(result.base_rent_amount, Decimal("3000.00"))

    def test_twenty_six_hours_include_two_extra_hours(self):
        result = self.calculate(
            rental_end_at=self.start + timedelta(hours=26),
        )

        self.assertEqual(result.base_rent_amount, Decimal("3800.00"))

    def test_services_use_contract_and_started_day_billing(self):
        result = self.calculate(
            rental_end_at=self.start + timedelta(hours=26),
            services=[
                ServiceLine(
                    "Детское кресло",
                    "per_contract",
                    Decimal("500.00"),
                ),
                ServiceLine(
                    "GPS",
                    "per_day",
                    Decimal("100.00"),
                ),
            ],
        )

        self.assertEqual(result.services_amount, Decimal("700.00"))
        self.assertEqual(result.total_amount, Decimal("4500.00"))

    def test_late_fuel_services_and_discount_are_combined(self):
        planned_return = self.start + timedelta(hours=26)
        result = self.calculate(
            rental_end_at=planned_return + timedelta(minutes=45),
            planned_return_at=planned_return,
            late_fee_per_hour=Decimal("300.00"),
            services=[
                ServiceLine(
                    "Детское кресло",
                    "per_contract",
                    Decimal("500.00"),
                ),
                ServiceLine(
                    "GPS",
                    "per_day",
                    Decimal("100.00"),
                ),
            ],
            issue_fuel_level=Decimal("80.00"),
            return_fuel_level=Decimal("65.00"),
            fuel_fee_per_percent=Decimal("50.00"),
            discount_amount=Decimal("200.00"),
        )

        self.assertEqual(result.base_rent_amount, Decimal("3950.00"))
        self.assertEqual(result.services_amount, Decimal("700.00"))
        self.assertEqual(result.late_fee_amount, Decimal("300.00"))
        self.assertEqual(result.fuel_fee_amount, Decimal("750.00"))
        self.assertEqual(result.total_amount, Decimal("5500.00"))

    def test_empty_services_collection_is_valid(self):
        result = self.calculate(
            rental_end_at=self.start + timedelta(hours=3),
            services=[],
        )

        self.assertEqual(result.services_amount, Decimal("0.00"))

    def test_zero_length_period_is_rejected(self):
        with self.assertRaises(ValueError):
            self.calculate(rental_end_at=self.start)

    def test_discount_above_rent_and_services_is_rejected(self):
        with self.assertRaises(ValueError):
            self.calculate(
                discount_amount=Decimal("3500.01"),
            )

    def test_fuel_above_one_hundred_percent_is_rejected(self):
        with self.assertRaises(ValueError):
            self.calculate(
                issue_fuel_level=Decimal("101.00"),
                return_fuel_level=Decimal("80.00"),
            )

    def test_exactly_twenty_four_hours_costs_one_daily_rate(self):
        result = self.calculate(
            rental_end_at=self.start + timedelta(hours=24),
        )

        self.assertEqual(result.billable_hours, 24)
        self.assertEqual(result.base_rent_amount, Decimal("3500.00"))

    def test_exactly_twenty_five_hours_adds_one_hourly_rate(self):
        result = self.calculate(
            rental_end_at=self.start + timedelta(hours=25),
        )

        self.assertEqual(result.billable_hours, 25)
        self.assertEqual(result.base_rent_amount, Decimal("3650.00"))

    def test_one_microsecond_past_due_time_counts_as_one_late_hour(self):
        planned_return = self.start + timedelta(hours=24)
        result = self.calculate(
            rental_end_at=planned_return + timedelta(microseconds=1),
            planned_return_at=planned_return,
            late_fee_per_hour=Decimal("300.00"),
        )

        self.assertEqual(result.late_hours, 1)
        self.assertEqual(result.late_fee_amount, Decimal("300.00"))


class RentalContractPersistenceTests(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_user(
            username="contract-test-manager",
            password="Test-Password-Only-2026!",
        )
        user.profile.role = UserProfile.Role.MANAGER
        user.profile.save(update_fields=("role",))
        self.client.force_login(user)
        self.start = timezone.now().replace(microsecond=0) + timedelta(days=30)
        self.end = self.start + timedelta(hours=25)
        self.customer = get_user_model().objects.create_user(
            username="contract-test-customer",
            password="Test-Password-Only-2026!",
            first_name="Иван",
            last_name="Тестовый",
        )
        self.customer.profile.role = UserProfile.Role.CUSTOMER
        self.customer.profile.verification_status = (
            UserProfile.VerificationStatus.APPROVED
        )
        self.customer.profile.document_type = "Паспорт РФ"
        self.customer.profile.document_number = "1234 567890"
        self.customer.profile.driving_license_number = "1234 567891"
        self.customer.profile.driving_license_valid_from = (
            timezone.localdate() - timedelta(days=3650)
        )
        self.customer.profile.driving_license_expires_on = (
            self.end.date() + timedelta(days=1)
        )
        self.customer.profile.save()
        self.customer.refresh_from_db()
        self.customer.profile.refresh_from_db()
        self.tariff = Tariff.objects.create(
            name="Тестовый эконом",
            vehicle_class="economy",
            daily_rate=Decimal("3500.00"),
            hourly_rate=Decimal("150.00"),
            late_fee_per_hour=Decimal("300.00"),
            fuel_fee_per_percent=Decimal("50.00"),
        )
        self.vehicle = Vehicle.objects.create(
            registration_number="Т001ТТ43",
            vin="TEST0000000000001",
            make="Тест",
            model="Автомобиль",
            vehicle_class="economy",
            tariff=self.tariff,
            mileage=1000,
            fuel_level=Decimal("80.00"),
        )
        self.per_contract_service = AdditionalService.objects.create(
            name="Тестовое кресло",
            billing_type=AdditionalService.BillingType.PER_CONTRACT,
            price=Decimal("500.00"),
        )
        self.per_day_service = AdditionalService.objects.create(
            name="Тестовый GPS",
            billing_type=AdditionalService.BillingType.PER_DAY,
            price=Decimal("100.00"),
        )

    def _create_vehicle(self, *, registration_number, vin):
        return Vehicle.objects.create(
            registration_number=registration_number,
            vin=vin,
            make="Тест",
            model="Автомобиль",
            vehicle_class="economy",
            tariff=self.tariff,
            mileage=1000,
            fuel_level=Decimal("80.00"),
        )

    def test_license_must_cover_the_planned_rental_end(self):
        self.customer.profile.driving_license_expires_on = (
            timezone.localtime(self.start).date() - timedelta(days=1)
        )
        self.customer.profile.save(update_fields=("driving_license_expires_on",))

        with self.assertRaises(ValidationError):
            create_rental_contract(
                customer_id=self.customer.pk,
                vehicle_id=self.vehicle.pk,
                starts_at=self.start,
                ends_at=self.end,
            )

        self.assertFalse(RentalContract.objects.exists())

    def test_vehicle_choices_include_registration_and_russian_class_labels(self):
        rental_form = RentalContractForm(data={"vehicle_class": "economy"})
        filter_form = ContractFilterForm()

        self.assertIn(self.vehicle, rental_form.fields["vehicle"].queryset)
        self.assertIn(
            ("economy", "Эконом"),
            rental_form.fields["vehicle_class"].choices,
        )
        self.assertEqual(
            rental_form.fields["vehicle"].label_from_instance(self.vehicle),
            "Тест Автомобиль (Т001ТТ43) — Эконом",
        )
        self.assertIn(("economy", "Эконом"), filter_form.fields["vehicle_class"].choices)
        self.assertEqual(str(self.tariff), "Тестовый эконом — Эконом")

    def test_vehicle_class_filters_vehicle_choices_and_availability(self):
        suv_tariff = Tariff.objects.create(
            name="Тестовый внедорожник",
            vehicle_class="suv",
            daily_rate=Decimal("5000.00"),
            hourly_rate=Decimal("250.00"),
            late_fee_per_hour=Decimal("400.00"),
            fuel_fee_per_percent=Decimal("60.00"),
        )
        suv = Vehicle.objects.create(
            registration_number="Т003ТТ43",
            vin="TEST0000000000003",
            make="Тест",
            model="Внедорожник",
            vehicle_class="suv",
            tariff=suv_tariff,
            mileage=1000,
            fuel_level=Decimal("80.00"),
        )
        rental_form = RentalContractForm(data={"vehicle_class": "suv"})

        self.assertNotIn(self.vehicle, rental_form.fields["vehicle"].queryset)
        self.assertIn(suv, rental_form.fields["vehicle"].queryset)

        response = self.client.get(
            reverse("contracts:available_vehicles"),
            {"vehicle_class": "suv"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [vehicle["id"] for vehicle in response.json()["vehicles"]],
            [suv.pk],
        )

        mismatch_response = self.client.post(
            reverse("contracts:create"),
            {
                "customer": self.customer.pk,
                "vehicle_class": "economy",
                "vehicle": suv.pk,
                "starts_at": self.start.strftime("%Y-%m-%dT%H:%M"),
                "ends_at": self.end.strftime("%Y-%m-%dT%H:%M"),
                "deposit": "0.00",
                "discount_amount": "0.00",
                "services": [],
            },
        )

        self.assertEqual(mismatch_response.status_code, 200)
        self.assertIn("vehicle", mismatch_response.context["form"].errors)
        self.assertFalse(RentalContract.objects.exists())

    def test_availability_api_excludes_booked_vehicle_and_contract_keeps_choice(self):
        other_vehicle = self._create_vehicle(
            registration_number="Т002ТТ43",
            vin="TEST0000000000002",
        )
        create_rental_contract(
            customer_id=self.customer.pk,
            vehicle_id=self.vehicle.pk,
            starts_at=self.start,
            ends_at=self.end,
        )
        response = self.client.get(
            reverse("contracts:available_vehicles"),
            {
                "vehicle_class": "economy",
                "starts_at": timezone.localtime(self.start).strftime("%Y-%m-%dT%H:%M"),
                "ends_at": timezone.localtime(self.end).strftime("%Y-%m-%dT%H:%M"),
            },
        )

        self.assertEqual(response.status_code, 200)
        vehicles = response.json()["vehicles"]
        self.assertEqual([vehicle["id"] for vehicle in vehicles], [other_vehicle.pk])
        self.assertIn("Т002ТТ43", vehicles[0]["label"])

        with self.assertRaisesRegex(ValidationError, "занят"):
            create_rental_contract(
                customer_id=self.customer.pk,
                vehicle_id=self.vehicle.pk,
                starts_at=self.start,
                ends_at=self.end,
            )
        self.assertEqual(RentalContract.objects.count(), 1)

        invalid_period = self.client.get(
            reverse("contracts:available_vehicles"),
            {
                "vehicle_class": "economy",
                "starts_at": timezone.localtime(self.end).strftime("%Y-%m-%dT%H:%M"),
                "ends_at": timezone.localtime(self.start).strftime("%Y-%m-%dT%H:%M"),
            },
        )
        self.assertEqual(invalid_period.status_code, 400)

    def test_license_must_be_valid_when_rental_starts(self):
        self.customer.profile.driving_license_valid_from = (
            timezone.localtime(self.start).date() + timedelta(days=1)
        )
        self.customer.profile.save(update_fields=("driving_license_valid_from",))

        with self.assertRaises(ValidationError):
            create_rental_contract(
                customer_id=self.customer.pk,
                vehicle_id=self.vehicle.pk,
                starts_at=self.start,
                ends_at=self.end,
            )

        self.assertFalse(RentalContract.objects.exists())

    def test_issue_rechecks_license_after_contract_confirmation(self):
        contract = create_rental_contract(
            customer_id=self.customer.pk,
            vehicle_id=self.vehicle.pk,
            starts_at=self.start,
            ends_at=self.end,
        )
        self.customer.profile.driving_license_valid_from = (
            timezone.localtime(self.start).date() + timedelta(days=1)
        )
        self.customer.profile.save(update_fields=("driving_license_valid_from",))

        with self.assertRaises(ValidationError):
            record_issue(
                contract_id=contract.pk,
                issued_at=self.start,
                mileage_at_issue=1000,
                fuel_level_at_issue=Decimal("80.00"),
            )

        contract.refresh_from_db()
        self.assertEqual(contract.status, RentalContract.Status.CONFIRMED)
        self.assertFalse(RentalIssue.objects.filter(contract=contract).exists())

    def test_issue_is_blocked_by_another_unreturned_rental(self):
        second_end = self.end + timedelta(days=2)
        self.customer.profile.driving_license_expires_on = second_end.date()
        self.customer.profile.save(update_fields=("driving_license_expires_on",))
        first = create_rental_contract(
            customer_id=self.customer.pk,
            vehicle_id=self.vehicle.pk,
            starts_at=self.start,
            ends_at=self.end,
        )
        record_issue(
            contract_id=first.pk,
            issued_at=self.start,
            mileage_at_issue=1000,
            fuel_level_at_issue=Decimal("80.00"),
        )
        second = RentalContract.objects.create(
            customer=self.customer,
            vehicle=self.vehicle,
            tariff=self.tariff,
            starts_at=self.start + timedelta(days=2),
            ends_at=self.end + timedelta(days=2),
            status=RentalContract.Status.CONFIRMED,
        )

        with self.assertRaisesRegex(ValidationError, "фактический возврат"):
            record_issue(
                contract_id=second.pk,
                issued_at=self.start + timedelta(days=2),
                mileage_at_issue=1000,
                fuel_level_at_issue=Decimal("80.00"),
            )

        second.refresh_from_db()
        self.assertEqual(second.status, RentalContract.Status.CONFIRMED)

    def test_issue_is_allowed_after_actual_return_even_after_planned_end(self):
        next_end = self.end + timedelta(days=2)
        self.customer.profile.driving_license_expires_on = next_end.date()
        self.customer.profile.save(update_fields=("driving_license_expires_on",))
        contract = create_rental_contract(
            customer_id=self.customer.pk,
            vehicle_id=self.vehicle.pk,
            starts_at=self.start,
            ends_at=self.end,
        )
        record_issue(
            contract_id=contract.pk,
            issued_at=self.start,
            mileage_at_issue=1000,
            fuel_level_at_issue=Decimal("80.00"),
        )
        record_return(
            contract_id=contract.pk,
            returned_at=self.end + timedelta(hours=2),
            mileage_at_return=1050,
            fuel_level_at_return=Decimal("70.00"),
        )

        next_contract = create_rental_contract(
            customer_id=self.customer.pk,
            vehicle_id=self.vehicle.pk,
            starts_at=self.end + timedelta(days=1),
            ends_at=self.end + timedelta(days=2),
        )
        issue = record_issue(
            contract_id=next_contract.pk,
            issued_at=self.end + timedelta(days=1),
            mileage_at_issue=1050,
            fuel_level_at_issue=Decimal("70.00"),
        )
        self.assertEqual(issue.contract_id, next_contract.pk)

    def test_issue_remains_blocked_after_planned_end_before_actual_return(self):
        contract = create_rental_contract(
            customer_id=self.customer.pk,
            vehicle_id=self.vehicle.pk,
            starts_at=self.start - timedelta(days=2),
            ends_at=self.start - timedelta(days=1),
        )
        record_issue(
            contract_id=contract.pk,
            issued_at=self.start - timedelta(days=2),
            mileage_at_issue=1000,
            fuel_level_at_issue=Decimal("80.00"),
        )

        repeated = create_rental_contract(
            customer_id=self.customer.pk,
            vehicle_id=self.vehicle.pk,
            starts_at=self.start,
            ends_at=self.end,
        )
        with self.assertRaisesRegex(ValidationError, "фактический возврат"):
            record_issue(
                contract_id=repeated.pk,
                issued_at=self.start,
                mileage_at_issue=1000,
                fuel_level_at_issue=Decimal("80.00"),
            )
    def test_return_at_issue_time_is_rejected_without_partial_writes(self):
        contract = create_rental_contract(
            customer_id=self.customer.pk,
            vehicle_id=self.vehicle.pk,
            starts_at=self.start,
            ends_at=self.end,
        )
        record_issue(
            contract_id=contract.pk,
            issued_at=self.start,
            mileage_at_issue=1000,
            fuel_level_at_issue=Decimal("80.00"),
        )

        with self.assertRaisesRegex(ValidationError, "позже времени выдачи"):
            record_return(
                contract_id=contract.pk,
                returned_at=self.start,
                mileage_at_return=1000,
                fuel_level_at_return=Decimal("80.00"),
            )

        self.assertFalse(RentalReturn.objects.filter(contract=contract).exists())
        self.assertFalse(ContractCharge.objects.filter(contract=contract).exists())
        contract.refresh_from_db()
        self.assertEqual(contract.status, RentalContract.Status.IN_RENT)

    def test_return_with_lower_mileage_is_rejected_without_partial_writes(self):
        contract = create_rental_contract(
            customer_id=self.customer.pk,
            vehicle_id=self.vehicle.pk,
            starts_at=self.start,
            ends_at=self.end,
        )
        record_issue(
            contract_id=contract.pk,
            issued_at=self.start,
            mileage_at_issue=1000,
            fuel_level_at_issue=Decimal("80.00"),
        )

        with self.assertRaises(ValidationError):
            record_return(
                contract_id=contract.pk,
                returned_at=self.end,
                mileage_at_return=999,
                fuel_level_at_return=Decimal("80.00"),
            )

        self.assertFalse(RentalReturn.objects.filter(contract=contract).exists())
        self.assertFalse(ContractCharge.objects.filter(contract=contract).exists())
        contract.refresh_from_db()
        self.assertEqual(contract.status, RentalContract.Status.IN_RENT)

    def test_services_and_return_charges_are_persisted(self):
        contract = create_rental_contract(
            customer_id=self.customer.pk,
            vehicle_id=self.vehicle.pk,
            starts_at=self.start,
            ends_at=self.end,
            services=[
                ServiceSelection(self.per_contract_service.pk),
                ServiceSelection(self.per_day_service.pk),
            ],
        )

        self.assertEqual(contract.service_items.count(), 2)
        self.assertEqual(
            sum(
                item.total_amount
                for item in contract.service_items.all()
            ),
            Decimal("700.00"),
        )

        self.per_contract_service.name = "Изменённое кресло"
        self.per_contract_service.price = Decimal("900.00")
        self.per_contract_service.save()

        record_issue(
            contract_id=contract.pk,
            issued_at=self.start,
            mileage_at_issue=1000,
            fuel_level_at_issue=Decimal("80.00"),
        )
        returned_at = self.end + timedelta(minutes=45)
        rental_return = record_return(
            contract_id=contract.pk,
            returned_at=returned_at,
            mileage_at_return=1050,
            fuel_level_at_return=Decimal("70.00"),
        )

        self.assertEqual(rental_return.final_amount, Decimal("5300.00"))
        self.assertEqual(
            rental_return.services_amount,
            Decimal("700.00"),
        )
        self.assertEqual(
            ContractCharge.objects.filter(contract=contract).count(),
            4,
        )
        self.assertEqual(
            ContractCharge.objects.filter(
                contract=contract,
                charge_type=ContractCharge.ChargeType.SERVICE,
            ).count(),
            2,
        )
        self.assertTrue(
            ContractCharge.objects.filter(
                contract=contract,
                description="Услуга: Тестовое кресло",
                amount=Decimal("500.00"),
            ).exists()
        )
        self.assertTrue(
            RentalReturn.objects.filter(
                contract=contract,
                final_amount=Decimal("5300.00"),
            ).exists()
        )

    def test_rental_scenario_uses_customer_account_through_contract_screens(self):
        selected_vehicle = self._create_vehicle(
            registration_number="Т002ТТ43",
            vin="TEST0000000000002",
        )
        contract_response = self.client.post(
            reverse("contracts:create"),
            {
                "customer": self.customer.pk,
                "vehicle": selected_vehicle.pk,
                "starts_at": self.start.strftime("%Y-%m-%dT%H:%M"),
                "ends_at": self.end.strftime("%Y-%m-%dT%H:%M"),
                "deposit": "500.00",
                "discount_amount": "0.00",
                "services": [
                    self.per_contract_service.pk,
                    self.per_day_service.pk,
                ],
            },
        )
        self.assertEqual(contract_response.status_code, 302)
        contract = RentalContract.objects.get(customer=self.customer)
        self.assertEqual(contract.vehicle_id, selected_vehicle.pk)

        issue_response = self.client.post(
            reverse("contracts:detail", args=[contract.pk]),
            {
                "action": "issue",
                "issued_at": self.start.strftime("%Y-%m-%dT%H:%M"),
                "mileage_at_issue": "1000",
                "fuel_level_at_issue": "80.00",
                "condition_notes": "Без замечаний",
            },
        )
        self.assertEqual(issue_response.status_code, 302)

        return_time = self.end + timedelta(minutes=45)
        return_response = self.client.post(
            reverse("contracts:detail", args=[contract.pk]),
            {
                "action": "return",
                "returned_at": return_time.strftime("%Y-%m-%dT%H:%M"),
                "mileage_at_return": "1050",
                "fuel_level_at_return": "70.00",
                "damage_charges": "0.00",
                "condition_notes": "Автомобиль принят",
            },
        )
        self.assertEqual(return_response.status_code, 302)

        contract.refresh_from_db()
        rental_return = RentalReturn.objects.get(contract=contract)
        self.assertEqual(contract.status, RentalContract.Status.CLOSED)
        self.assertEqual(rental_return.final_amount, Decimal("5300.00"))
        self.assertContains(
            self.client.get(reverse("contracts:detail", args=[contract.pk])),
            "Итог возврата",
        )

    def test_contract_screen_shows_license_error_and_saves_nothing(self):
        self.customer.profile.driving_license_expires_on = (
            self.start.date() - timedelta(days=1)
        )
        self.customer.profile.save(update_fields=("driving_license_expires_on",))

        response = self.client.post(
            reverse("contracts:create"),
            {
                "customer": self.customer.pk,
                "vehicle": self.vehicle.pk,
                "starts_at": self.start.strftime("%Y-%m-%dT%H:%M"),
                "ends_at": self.end.strftime("%Y-%m-%dT%H:%M"),
                "deposit": "0.00",
                "discount_amount": "0.00",
                "services": [],
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Водительское удостоверение должно действовать")
        self.assertFalse(RentalContract.objects.exists())
        self.assertTrue(
            AuditEntry.objects.filter(
                action=AuditEntry.Action.CONTRACT_CREATED,
                result=AuditEntry.Result.FAILURE,
            ).exists()
        )

    def test_contract_filters_and_csv_export_share_the_same_result_set(self):
        create_rental_contract(
            customer_id=self.customer.pk,
            vehicle_id=self.vehicle.pk,
            starts_at=self.start,
            ends_at=self.end,
        )
        parameters = {
            "q": "Тестовый",
            "status": RentalContract.Status.CONFIRMED,
            "vehicle_class": "economy",
            "starts_from": timezone.localtime(self.start).date().isoformat(),
            "starts_to": timezone.localtime(self.start).date().isoformat(),
            "amount_min": "3600.00",
            "amount_max": "3700.00",
            "sort_by": "estimated_amount",
            "order": "asc",
        }

        listing = self.client.get(reverse("contracts:list"), parameters)
        export = self.client.get(reverse("contracts:export"), parameters)

        self.assertEqual(listing.status_code, 200)
        self.assertEqual(listing.context["result_count"], 1)
        self.assertContains(listing, "Найдено: 1")
        self.assertEqual(export.status_code, 200)
        self.assertIn("Расчётная сумма", export.content.decode("utf-8-sig"))

    def test_contract_search_without_matches_shows_zero_count(self):
        response = self.client.get(
            reverse("contracts:list"),
            {"q": "регистрационный номер которого нет"},
        )

        self.assertContains(response, "По заданным условиям договоры не найдены")
        self.assertContains(response, "Найдено: 0")

    def test_contract_list_compacts_advanced_filters_and_create_actions(self):
        response = self.client.get(reverse("contracts:list"))

        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context["advanced_filters_active"])
        self.assertContains(response, "Дополнительные фильтры")
        self.assertContains(response, "Новый договор")
        self.assertContains(response, "Оформить договор", count=1)

        filtered = self.client.get(
            reverse("contracts:list"),
            {"starts_from": self.start.date().isoformat()},
        )

        self.assertTrue(filtered.context["advanced_filters_active"])
        self.assertContains(
            filtered,
            'class="advanced-filter-disclosure" open',
        )


@skipUnless(connection.vendor == "postgresql", "This test requires PostgreSQL.")
class ConcurrentRentalCreationTests(TransactionTestCase):
    def setUp(self):
        self.start = timezone.now().replace(microsecond=0) + timedelta(days=30)
        self.end = self.start + timedelta(days=1)
        self.tariff = Tariff.objects.create(
            name="Конкурентный тариф",
            vehicle_class="economy",
            daily_rate=Decimal("3500.00"),
            hourly_rate=Decimal("150.00"),
        )
        self.vehicle = Vehicle.objects.create(
            registration_number="К001КК43",
            vin="CONCURVEHICLE0001",
            make="Тест",
            model="Автомобиль",
            vehicle_class="economy",
            tariff=self.tariff,
        )
        self.customers = []
        for index in range(2):
            customer = get_user_model().objects.create_user(
                username=f"concurrent-customer-{index}",
                password="Test-Password-Only-2026!",
            )
            customer.profile.role = UserProfile.Role.CUSTOMER
            customer.profile.verification_status = (
                UserProfile.VerificationStatus.APPROVED
            )
            customer.profile.driving_license_valid_from = (
                timezone.localdate() - timedelta(days=365)
            )
            customer.profile.driving_license_expires_on = (
                timezone.localtime(self.end).date() + timedelta(days=1)
            )
            customer.profile.save(
                update_fields=(
                    "role",
                    "verification_status",
                    "driving_license_valid_from",
                    "driving_license_expires_on",
                )
            )
            self.customers.append(customer)

    def test_simultaneous_requests_create_only_one_rental_for_vehicle(self):
        barrier = Barrier(2)
        original_atomic = transaction.atomic

        def synchronized_atomic(*args, **kwargs):
            barrier.wait(timeout=15)
            return original_atomic(*args, **kwargs)

        def request_rental(customer_id):
            close_old_connections()
            try:
                try:
                    create_rental_contract(
                        customer_id=customer_id,
                        vehicle_id=self.vehicle.pk,
                        starts_at=self.start,
                        ends_at=self.end,
                    )
                except (ValidationError, IntegrityError):
                    return "rejected"
                return "created"
            finally:
                close_old_connections()

        with patch(
            "apps.contracts.services.transaction",
            SimpleNamespace(atomic=synchronized_atomic),
        ):
            with ThreadPoolExecutor(max_workers=2) as executor:
                results = list(
                    executor.map(
                        request_rental,
                        [customer.pk for customer in self.customers],
                    )
                )

        self.assertCountEqual(results, ["created", "rejected"])
        self.assertEqual(
            RentalContract.objects.filter(
                vehicle=self.vehicle,
                status__in=(
                    RentalContract.Status.CONFIRMED,
                    RentalContract.Status.IN_RENT,
                ),
            ).count(),
            1,
        )
