from datetime import timedelta
from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone

from apps.analytics.management.commands.seed_demo_data import (
    Command as SeedDemoDataCommand,
)
from apps.audit.models import AuditEntry
from apps.contracts.models import RentalContract
from apps.fleet.models import Vehicle


class DemoDataCommandTests(TestCase):
    def test_demo_command_creates_current_demo_set_and_is_repeatable(self):
        call_command("seed_demo_data", stdout=StringIO())

        for username in ("admin-1", "manager-1", "employee-1", "customer-1", "customer-2"):
            self.assertTrue(
                get_user_model().objects.filter(username=username).exists()
            )
        self.assertEqual(
            get_user_model().objects.filter(username__in=[
                "admin-1",
                "manager-1",
                "employee-1",
                "customer-1",
                "customer-2",
            ]).count(),
            5,
        )
        self.assertEqual(Vehicle.objects.filter(vin__startswith="DEMO").count(), 40)
        self.assertEqual(RentalContract.objects.filter(customer__username__startswith="customer-").count(), 32)
        self.assertGreater(AuditEntry.objects.filter(object_label__startswith="Демо ").count(), 0)

        call_command("seed_demo_data", stdout=StringIO())

        self.assertEqual(Vehicle.objects.filter(vin__startswith="DEMO").count(), 40)
        self.assertEqual(RentalContract.objects.filter(customer__username__startswith="customer-").count(), 32)

    def test_demo_command_is_repeatable_on_a_later_day(self):
        first_seed_day = timezone.localdate()
        call_command("seed_demo_data", stdout=StringIO())
        contract_count = RentalContract.objects.count()

        with patch(
            "apps.analytics.management.commands.seed_demo_data.timezone.localdate",
            return_value=first_seed_day + timedelta(days=1),
        ):
            call_command("seed_demo_data", stdout=StringIO())

        self.assertEqual(RentalContract.objects.count(), contract_count)

    def test_failed_demo_command_rolls_back_created_records(self):
        with patch.object(
            SeedDemoDataCommand,
            "_create_active_contracts",
            side_effect=RuntimeError("test failure"),
        ):
            with self.assertRaises(RuntimeError):
                call_command("seed_demo_data", stdout=StringIO())

        self.assertFalse(
            get_user_model().objects.filter(username="admin-1").exists()
        )
        self.assertFalse(Vehicle.objects.filter(vin__startswith="DEMO").exists())
