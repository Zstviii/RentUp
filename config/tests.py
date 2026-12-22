from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase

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
