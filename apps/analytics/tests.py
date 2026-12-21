from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import timezone

from apps.analytics.forms import AnalyticsPeriodForm
from apps.analytics.services import rental_analytics
from apps.accounts.models import UserProfile
from apps.contracts.models import AdditionalService
from apps.contracts.services import ServiceSelection, create_rental_contract
from apps.fleet.models import Tariff, Vehicle
from apps.returns.services import record_issue, record_return


class AnalyticsPeriodFormTests(SimpleTestCase):
    def test_date_inputs_render_initial_values_in_browser_format(self):
        form = AnalyticsPeriodForm(
            initial={
                "date_from": date(2026, 3, 5),
                "date_to": date(2026, 3, 12),
            }
        )

        self.assertIn('value="2026-03-05"', form.as_p())
        self.assertIn('value="2026-03-12"', form.as_p())


class RentalAnalyticsTests(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_user(
            username="analytics-test-manager",
            password="Test-Password-Only-2026!",
        )
        user.profile.role = UserProfile.Role.MANAGER
        user.profile.save(update_fields=("role",))
        self.client.force_login(user)
        self.today = timezone.localdate()
        self.additional_service = AdditionalService.objects.create(
            name="Аналитическая услуга",
            billing_type=AdditionalService.BillingType.PER_CONTRACT,
            price=Decimal("500.00"),
        )

    def _create_completed_rental(self, *, index, vehicle_class, daily_rate, service=False):
        start = timezone.now().replace(minute=0, second=0, microsecond=0) - timedelta(
            days=5 + index * 2
        )
        end = start + timedelta(hours=24)
        customer = get_user_model().objects.create_user(
            username=f"analytics-customer-{index}",
            password="Test-Password-Only-2026!",
            first_name=f"Клиент {index}",
            last_name=f"Прокатный {index}",
        )
        customer.profile.role = UserProfile.Role.CUSTOMER
        customer.profile.verification_status = UserProfile.VerificationStatus.APPROVED
        customer.profile.document_type = "Паспорт РФ"
        customer.profile.document_number = f"{index:04d} {index + 1:06d}"
        customer.profile.driving_license_number = f"{index:04d} {index + 1:06d}"
        customer.profile.driving_license_valid_from = (
            start.date() - timedelta(days=3650)
        )
        customer.profile.driving_license_expires_on = end.date() + timedelta(days=365)
        customer.profile.save()
        tariff = Tariff.objects.create(
            name=f"Тариф аналитики {index}",
            vehicle_class=vehicle_class,
            daily_rate=daily_rate,
            hourly_rate="200.00",
            late_fee_per_hour="300.00",
            fuel_fee_per_percent="50.00",
        )
        vehicle = Vehicle.objects.create(
            registration_number=f"AN-{index:04d}",
            vin=f"ANALYTICS{index:08d}",
            make="Тест",
            model=f"Автомобиль {index}",
            vehicle_class=vehicle_class,
            tariff=tariff,
            mileage=1000,
            fuel_level="80.00",
        )
        selections = (
            [ServiceSelection(self.additional_service.pk)] if service else []
        )
        contract = create_rental_contract(
            customer_id=customer.pk,
            vehicle_class=vehicle_class,
            starts_at=start,
            ends_at=end,
            services=selections,
        )
        record_issue(
            contract_id=contract.pk,
            issued_at=start,
            mileage_at_issue=vehicle.mileage,
            fuel_level_at_issue=vehicle.fuel_level,
        )
        rental_return = record_return(
            contract_id=contract.pk,
            returned_at=end,
            mileage_at_return=vehicle.mileage + 50,
            fuel_level_at_return=vehicle.fuel_level,
        )
        return rental_return

    def test_metrics_and_categories_match_saved_returns(self):
        economy_return = self._create_completed_rental(
            index=1,
            vehicle_class="economy",
            daily_rate=Decimal("3200.00"),
        )
        comfort_return = self._create_completed_rental(
            index=2,
            vehicle_class="comfort",
            daily_rate=Decimal("5100.00"),
            service=True,
        )

        report = rental_analytics(
            date_from=self.today - timedelta(days=30),
            date_to=self.today,
        )

        self.assertEqual(report["started_contracts"], 2)
        self.assertEqual(report["completed_rentals"], 2)
        self.assertEqual(
            report["revenue"],
            economy_return.final_amount + comfort_return.final_amount,
        )
        self.assertEqual(report["average_duration_hours"], Decimal("24.00"))
        self.assertEqual(report["unique_vehicles"], 2)
        self.assertEqual(
            {row["label"]: row["rental_count"] for row in report["vehicle_classes"]},
            {"Комфорт": 1, "Эконом": 1},
        )
        self.assertEqual(report["services"][0]["service_name"], "Аналитическая услуга")

    def test_report_recalculates_after_a_return_is_saved(self):
        self._create_completed_rental(
            index=3,
            vehicle_class="economy",
            daily_rate=Decimal("3200.00"),
        )
        start = self.today - timedelta(days=30)
        report_before = rental_analytics(date_from=start, date_to=self.today)

        self._create_completed_rental(
            index=4,
            vehicle_class="comfort",
            daily_rate=Decimal("5100.00"),
        )
        report_after = rental_analytics(date_from=start, date_to=self.today)

        self.assertEqual(report_before["completed_rentals"], 1)
        self.assertEqual(report_after["completed_rentals"], 2)

    def test_date_range_excludes_returns_outside_selected_period(self):
        rental_return = self._create_completed_rental(
            index=5,
            vehicle_class="economy",
            daily_rate=Decimal("3200.00"),
        )

        report = rental_analytics(
            date_from=timezone.localtime(rental_return.returned_at).date()
            + timedelta(days=1),
            date_to=timezone.localtime(rental_return.returned_at).date()
            + timedelta(days=3),
        )

        self.assertEqual(report["completed_rentals"], 0)
        self.assertEqual(report["revenue"], Decimal("0.00"))
        self.assertIsNone(report["average_revenue"])
        self.assertIsNone(report["average_duration_hours"])

    def test_dashboard_and_export_label_missing_averages_as_no_data(self):
        parameters = {
            "date_from": self.today.isoformat(),
            "date_to": self.today.isoformat(),
        }
        dashboard = self.client.get(reverse("analytics:dashboard"), parameters)

        self.assertEqual(dashboard.status_code, 200)
        self.assertContains(dashboard, "Нет данных", count=2)

        export = self.client.get(reverse("analytics:export"), parameters)

        self.assertEqual(export.status_code, 200)
        self.assertEqual(
            export.content.decode("utf-8-sig").count("Нет данных"),
            2,
        )

    def test_analytics_export_contains_selected_period_and_russian_headings(self):
        self._create_completed_rental(
            index=6,
            vehicle_class="economy",
            daily_rate=Decimal("3200.00"),
        )
        date_from = (self.today - timedelta(days=30)).isoformat()
        date_to = self.today.isoformat()

        response = self.client.get(
            reverse("analytics:export"),
            {"date_from": date_from, "date_to": date_to},
        )

        self.assertEqual(response.status_code, 200)
        content = response.content.decode("utf-8-sig")
        self.assertIn("Показатель или категория", content)
        self.assertIn("Выручка", content)

    def test_dashboard_renders_live_metrics_and_both_charts(self):
        self._create_completed_rental(
            index=7,
            vehicle_class="economy",
            daily_rate=Decimal("3200.00"),
        )

        response = self.client.get(reverse("analytics:dashboard"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Средняя длительность")
        self.assertContains(response, "Выручка по месяцам возврата")
        self.assertContains(response, "Количество аренд по классам")
