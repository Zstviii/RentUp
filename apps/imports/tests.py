from datetime import date

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import UserProfile
from apps.audit.models import AuditEntry
from apps.fleet.models import Tariff, Vehicle


class ImportInterfaceTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.admin = User.objects.create_superuser(
            username="import-admin",
            password="Test-Password-Only-2026!",
            email="import-admin@example.test",
        )
        self.customer = User.objects.create_user(
            username="import-customer",
            password="Test-Password-Only-2026!",
        )
        self.customer.profile.role = UserProfile.Role.CUSTOMER
        self.customer.profile.driving_license_valid_from = date(2020, 1, 1)
        self.customer.profile.driving_license_expires_on = date(2030, 1, 1)
        self.customer.profile.save(
            update_fields=(
                "role",
                "driving_license_valid_from",
                "driving_license_expires_on",
            )
        )
        self.client.force_login(self.admin)

    def upload(self, content, *, name="import.csv", entity="tariff"):
        return self.client.post(
            reverse("imports:upload"),
            {
                "entity": entity,
                "file": SimpleUploadedFile(
                    name,
                    content.encode("utf-8"),
                    content_type="text/csv",
                ),
            },
        )

    def test_valid_tariff_csv_is_previewed_then_imported(self):
        response = self.upload(
            "name,vehicle_class,daily_rate,hourly_rate,late_fee_per_hour,fuel_fee_per_percent,is_active\n"
            "Импортный эконом,economy,3000,120,300,50,true\n"
        )
        self.assertRedirects(response, reverse("imports:preview"))

        preview = self.client.get(reverse("imports:preview"))
        self.assertContains(preview, "Всего записей")
        preview_data = self.client.session["rentup_import_preview"]
        confirm = self.client.post(
            reverse("imports:confirm"),
            {"file_hash": preview_data["file_hash"]},
        )

        self.assertRedirects(confirm, reverse("imports:preview"))
        self.assertTrue(
            Tariff.objects.filter(
                name="Импортный эконом",
                vehicle_class="economy",
            ).exists()
        )
        self.assertTrue(
            AuditEntry.objects.filter(action=AuditEntry.Action.DATA_IMPORTED).exists()
        )

    def test_invalid_format_is_rejected(self):
        response = self.client.post(
            reverse("imports:upload"),
            {
                "entity": "tariff",
                "file": SimpleUploadedFile(
                    "import.txt",
                    b"not supported",
                    content_type="text/plain",
                ),
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Поддерживаются только CSV, XLSX и JSON")

    def test_missing_required_field_is_reported_without_database_writes(self):
        response = self.upload(
            "name,vehicle_class,daily_rate\n"
            "Без часа,economy,3000\n"
        )

        self.assertRedirects(response, reverse("imports:preview"))
        preview = self.client.get(reverse("imports:preview"))
        self.assertContains(preview, "Отсутствует обязательное поле")
        self.assertFalse(Tariff.objects.filter(name="Без часа").exists())

    def test_repeat_file_import_skips_database_duplicate(self):
        content = (
            "name,vehicle_class,daily_rate,hourly_rate,late_fee_per_hour,fuel_fee_per_percent,is_active\n"
            "Повторный эконом,economy,3000,120,300,50,true\n"
        )
        first = self.upload(content)
        self.assertRedirects(first, reverse("imports:preview"))
        preview_data = self.client.session["rentup_import_preview"]
        self.client.post(
            reverse("imports:confirm"),
            {"file_hash": preview_data["file_hash"]},
        )

        second = self.upload(content)
        self.assertRedirects(second, reverse("imports:preview"))
        preview = self.client.get(reverse("imports:preview"))
        self.assertContains(preview, "Запись уже существует в базе данных")
        self.assertEqual(
            Tariff.objects.filter(name="Повторный эконом").count(),
            1,
        )

    def test_vehicle_import_rejects_unknown_tariff_or_mismatched_class(self):
        Tariff.objects.create(
            name="SUV тариф",
            vehicle_class="suv",
            daily_rate="5000",
            hourly_rate="200",
        )
        response = self.upload(
            "registration_number,vin,make,model,vehicle_class,tariff_name,mileage,fuel_level,status\n"
            "А100АА43,TEST0000000000100,Тест,Авто,economy,SUV тариф,100,80,ready\n",
            name="vehicles.csv",
            entity="vehicle",
        )

        self.assertRedirects(response, reverse("imports:preview"))
        preview = self.client.get(reverse("imports:preview"))
        self.assertContains(preview, "другой класс")
        self.assertFalse(Vehicle.objects.filter(vin="TEST0000000000100").exists())

    def test_customer_cannot_open_import_interface(self):
        self.client.force_login(self.customer)

        response = self.client.get(reverse("imports:upload"))

        self.assertEqual(response.status_code, 403)
