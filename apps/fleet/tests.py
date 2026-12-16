from decimal import Decimal

from django.test import TestCase

from apps.fleet.services import create_tariff


class CreateTariffTests(TestCase):
    def test_saves_all_supplied_rates(self):
        tariff = create_tariff(
            name="Тестовый тариф",
            vehicle_class="economy",
            daily_rate=Decimal("3500.00"),
            hourly_rate=Decimal("150.00"),
            late_fee_per_hour=Decimal("300.00"),
            fuel_fee_per_percent=Decimal("50.00"),
        )

        self.assertEqual(tariff.daily_rate, Decimal("3500.00"))
        self.assertEqual(tariff.hourly_rate, Decimal("150.00"))
        self.assertEqual(tariff.late_fee_per_hour, Decimal("300.00"))
        self.assertEqual(tariff.fuel_fee_per_percent, Decimal("50.00"))
