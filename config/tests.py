from io import StringIO

from django.core.management import call_command
from django.test import TestCase

from apps.audit.models import AuditEntry
from apps.clients.models import Client
from apps.contracts.models import RentalContract
from apps.fleet.models import Vehicle


class DemoDataCommandTests(TestCase):
    def test_demo_command_creates_at_least_thirty_records_and_is_repeatable(self):
        call_command("seed_demo_data", stdout=StringIO())

        client_count = Client.objects.filter(document_type="DEMO").count()
        vehicle_count = Vehicle.objects.filter(vin__startswith="DEMO").count()
        contract_count = RentalContract.objects.filter(
            client__document_type="DEMO"
        ).count()
        entry_count = AuditEntry.objects.filter(
            object_label__startswith="Демо "
        ).count()

        self.assertGreaterEqual(client_count, 30)
        self.assertEqual(vehicle_count, 12)
        self.assertEqual(contract_count, 42)
        self.assertGreater(entry_count, 0)

        call_command("seed_demo_data", stdout=StringIO())

        self.assertEqual(Client.objects.filter(document_type="DEMO").count(), client_count)
        self.assertEqual(
            RentalContract.objects.filter(client__document_type="DEMO").count(),
            contract_count,
        )
