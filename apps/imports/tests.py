from io import BytesIO
import json
from datetime import date
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from threading import Barrier
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, close_old_connections, connection
from django.test import TestCase, TransactionTestCase
from django.urls import reverse

from openpyxl import Workbook

from apps.accounts.models import UserProfile
from apps.audit.models import AuditEntry
from apps.fleet.models import Tariff, Vehicle
from apps.fleet.services import create_vehicle
from apps.imports.models import ImportBatch
from apps.imports.services import confirm_import, parse_import_file, validate_rows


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

    def test_manager_and_employee_can_open_import_interface(self):
        User = get_user_model()
        for role in (UserProfile.Role.MANAGER, UserProfile.Role.EMPLOYEE):
            with self.subTest(role=role):
                user = User.objects.create_user(
                    username=f"import-{role}",
                    password="Test-Password-Only-2026!",
                )
                user.profile.role = role
                user.profile.save(update_fields=("role",))
                self.client.force_login(user)

                response = self.client.get(reverse("imports:upload"))

                self.assertEqual(response.status_code, 200)
                self.assertContains(response, "Импорт данных")

    def upload(self, content, *, name="import.csv", entity="tariff"):
        content_type = {
            "csv": "text/csv",
            "json": "application/json",
            "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        }[name.rsplit(".", 1)[-1].lower()]
        data = content.encode("utf-8") if isinstance(content, str) else content
        return self.client.post(
            reverse("imports:upload"),
            {
                "entity": entity,
                "file": SimpleUploadedFile(
                    name,
                    data,
                    content_type=content_type,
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
        self.assertContains(preview, "Импортный эконом")
        self.assertContains(preview, "К импорту")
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
        self.assertContains(preview, "Без часа")
        self.assertFalse(Tariff.objects.filter(name="Без часа").exists())

    def test_csv_preview_displays_valid_and_invalid_source_rows(self):
        response = self.upload(
            "name,vehicle_class,daily_rate,hourly_rate,is_active\n"
            "CSV корректный,economy,3000,120,true\n"
            "CSV ошибка,economy,не число,120,true\n"
        )
        self.assertRedirects(response, reverse("imports:preview"))

        preview = self.client.get(reverse("imports:preview"))

        self.assertContains(preview, "CSV корректный")
        self.assertContains(preview, "CSV ошибка")
        self.assertContains(preview, "не число")
        self.assertContains(preview, "Поле")
        self.assertContains(preview, "2")
        self.assertContains(preview, "3")
        self.assertContains(preview, "Ошибок:")
        self.assertContains(preview, "Будет импортировано:")
        self.assertContains(preview, "Ошибка")

    def test_xlsx_preview_displays_source_cells_and_row_numbers(self):
        workbook = Workbook()
        sheet = workbook.active
        sheet.append(["name", "vehicle_class", "daily_rate", "hourly_rate", "is_active"])
        sheet.append(["XLSX корректный", "economy", 3000, 120, True])
        sheet.append(["XLSX ошибка", "economy", "некорректно", 120, True])
        buffer = BytesIO()
        workbook.save(buffer)

        response = self.upload(buffer.getvalue(), name="tariffs.xlsx")
        self.assertRedirects(response, reverse("imports:preview"))

        preview = self.client.get(reverse("imports:preview"))

        self.assertContains(preview, "name")
        self.assertContains(preview, "XLSX корректный")
        self.assertContains(preview, "XLSX ошибка")
        self.assertContains(preview, "некорректно")
        self.assertContains(preview, "3")
        preview_data = self.client.session["rentup_import_preview"]
        confirm = self.client.post(
            reverse("imports:confirm"),
            {"file_hash": preview_data["file_hash"]},
        )
        self.assertRedirects(confirm, reverse("imports:preview"))
        self.assertTrue(Tariff.objects.filter(name="XLSX корректный").exists())

    def test_json_preview_displays_source_values_and_validation_reason(self):
        response = self.upload(
            json.dumps([
                {
                    "name": "JSON корректный",
                    "vehicle_class": "economy",
                    "daily_rate": 3000,
                    "hourly_rate": 120,
                    "is_active": True,
                },
                {
                    "name": "JSON ошибка",
                    "vehicle_class": "economy",
                    "daily_rate": "не число",
                    "hourly_rate": 120,
                    "is_active": False,
                },
            ], ensure_ascii=False),
            name="tariffs.json",
        )
        self.assertRedirects(response, reverse("imports:preview"))

        preview = self.client.get(reverse("imports:preview"))

        self.assertContains(preview, "JSON корректный")
        self.assertContains(preview, "JSON ошибка")
        self.assertContains(preview, "не число")
        self.assertContains(preview, "3")
        preview_data = self.client.session["rentup_import_preview"]
        confirm = self.client.post(
            reverse("imports:confirm"),
            {"file_hash": preview_data["file_hash"]},
        )
        self.assertRedirects(confirm, reverse("imports:preview"))
        self.assertTrue(Tariff.objects.filter(name="JSON корректный").exists())

    def test_preview_escapes_uploaded_html(self):
        response = self.upload(
            "name,vehicle_class,daily_rate,hourly_rate\n"
            "<script>alert(1)</script>,economy,3000,120\n"
        )
        self.assertRedirects(response, reverse("imports:preview"))

        preview = self.client.get(reverse("imports:preview"))

        self.assertContains(preview, "&lt;script&gt;alert(1)&lt;/script&gt;")
        self.assertNotContains(preview, "<script>alert(1)</script>")

    def test_large_import_preview_is_paginated(self):
        records = [
            f"Пагинация {index:02},economy,3000,120,true"
            for index in range(30)
        ]
        response = self.upload(
            "name,vehicle_class,daily_rate,hourly_rate,is_active\n"
            + "\n".join(records)
            + "\n"
        )
        self.assertRedirects(response, reverse("imports:preview"))

        first_page = self.client.get(reverse("imports:preview"))
        second_page = self.client.get(reverse("imports:preview"), {"page": "2"})

        self.assertContains(first_page, "Страница 1 из 2")
        self.assertContains(first_page, "Пагинация 00")
        self.assertNotContains(first_page, "Пагинация 29")
        self.assertContains(second_page, "Страница 2 из 2")
        self.assertContains(second_page, "Пагинация 29")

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

    def test_confirming_same_file_hash_twice_is_idempotent(self):
        content = (
            "name,vehicle_class,daily_rate,hourly_rate,late_fee_per_hour,fuel_fee_per_percent,is_active\n"
            "Идемпотентный эконом,economy,3000,120,300,50,true\n"
        )
        _, rows = parse_import_file(
            SimpleUploadedFile("idempotent.csv", content.encode(), content_type="text/csv")
        )
        valid, rejected, duplicates = validate_rows("tariff", rows)
        self.assertEqual((len(valid), len(rejected), len(duplicates)), (1, 0, 0))
        file_hash = sha256(content.encode()).hexdigest()

        first = confirm_import("tariff", valid, file_hash=file_hash, actor=self.admin)
        second = confirm_import("tariff", valid, file_hash=file_hash, actor=self.admin)

        self.assertEqual(len(first[0]), 1)
        self.assertEqual(first[1:], ([], []))
        self.assertEqual(second[0], [])
        self.assertEqual(len(second[1]), 1)
        self.assertIn("уже был обработан", second[1][0]["reason"])
        self.assertEqual(
            Tariff.objects.filter(name="Идемпотентный эконом").count(),
            1,
        )
        self.assertEqual(ImportBatch.objects.count(), 1)

    def test_integrity_error_for_one_vehicle_does_not_break_next_row(self):
        tariff = Tariff.objects.create(
            name="Импортный тариф для восстановления транзакции",
            vehicle_class="economy",
            daily_rate="3500.00",
            hourly_rate="150.00",
        )
        rows = [
            {
                "_line": 2,
                "registration_number": "А200АА43",
                "vin": "TEST0000000000301",
                "make": "Тест",
                "model": "Конфликт",
                "vehicle_class": "economy",
                "tariff_name": tariff.name,
                "mileage": 10,
                "fuel_level": "80.00",
                "status": Vehicle.Status.MAINTENANCE,
            },
            {
                "_line": 3,
                "registration_number": "А201АА43",
                "vin": "TEST0000000000302",
                "make": "Тест",
                "model": "Успешная запись",
                "vehicle_class": "economy",
                "tariff_name": tariff.name,
                "mileage": 20,
                "fuel_level": "90.00",
                "status": Vehicle.Status.MAINTENANCE,
            },
        ]
        original_save = Vehicle.save

        def fail_first_save(vehicle, *args, **kwargs):
            if vehicle.registration_number == "А200АА43":
                raise IntegrityError("simulated unique conflict")
            return original_save(vehicle, *args, **kwargs)

        with patch.object(Vehicle, "save", autospec=True, side_effect=fail_first_save):
            created, skipped, rejected = confirm_import(
                "vehicle",
                rows,
                file_hash=sha256(b"row-level-integrity").hexdigest(),
                actor=self.admin,
            )

        self.assertEqual(len(created), 1)
        self.assertEqual(skipped, [])
        self.assertEqual(len(rejected), 1)
        self.assertEqual(rejected[0]["line"], 2)
        self.assertTrue(Vehicle.objects.filter(vin="TEST0000000000302").exists())
        self.assertEqual(ImportBatch.objects.get().rejected_count, 1)

    def test_unexpected_error_rolls_back_import_batch_and_prior_rows(self):
        tariff = Tariff.objects.create(
            name="Импортный тариф для отката",
            vehicle_class="economy",
            daily_rate="3500.00",
            hourly_rate="150.00",
        )
        rows = [
            {
                "_line": 2,
                "registration_number": "А202АА43",
                "vin": "TEST0000000000303",
                "make": "Тест",
                "model": "Первая",
                "vehicle_class": "economy",
                "tariff_name": tariff.name,
                "mileage": 10,
                "fuel_level": "80.00",
                "status": Vehicle.Status.MAINTENANCE,
            },
            {
                "_line": 3,
                "registration_number": "А203АА43",
                "vin": "TEST0000000000304",
                "make": "Тест",
                "model": "Вторая",
                "vehicle_class": "economy",
                "tariff_name": tariff.name,
                "mileage": 20,
                "fuel_level": "90.00",
                "status": Vehicle.Status.MAINTENANCE,
            },
        ]
        original_save = Vehicle.save

        def fail_second_save(vehicle, *args, **kwargs):
            if vehicle.registration_number == "А203АА43":
                raise RuntimeError("unexpected critical failure")
            return original_save(vehicle, *args, **kwargs)

        with patch.object(Vehicle, "save", autospec=True, side_effect=fail_second_save):
            with self.assertRaisesRegex(RuntimeError, "critical failure"):
                confirm_import(
                    "vehicle",
                    rows,
                    file_hash=sha256(b"critical-import-error").hexdigest(),
                    actor=self.admin,
                )

        self.assertFalse(Vehicle.objects.filter(vin__startswith="TEST000000000030").exists())
        self.assertFalse(
            ImportBatch.objects.filter(
                file_hash=sha256(b"critical-import-error").hexdigest()
            ).exists()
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

    def test_vehicle_preview_rejects_archived_status(self):
        Tariff.objects.create(
            name="Тариф", vehicle_class="economy", daily_rate="3500", hourly_rate="150",
        )
        content = (
            "registration_number,vin,make,model,vehicle_class,tariff_name,mileage,fuel_level,status\n"
            "А300АА43,TEST0000000000401,Тест,Архив,economy,Тариф,100,80,archived\n"
        )
        response = self.upload(content, name="vehicles.csv", entity="vehicle")
        self.assertRedirects(response, reverse("imports:preview"))
        self.assertContains(self.client.get(reverse("imports:preview")), "Недопустимый статус")
        self.assertEqual(self.client.session["rentup_import_preview"]["valid"], [])

    def test_vehicle_preview_rejects_ready_status_with_inactive_tariff(self):
        tariff = Tariff.objects.create(
            name="Неактивный тариф",
            vehicle_class="economy",
            daily_rate="3500.00",
            hourly_rate="150.00",
            is_active=False,
        )
        content = (
            "registration_number,vin,make,model,vehicle_class,tariff_name,mileage,fuel_level,status\n"
            "А300АА43,TEST0000000000401,Тест,Готовый,economy,"
            f"{tariff.name},100,80,ready\n"
        )

        response = self.upload(content, name="vehicles.csv", entity="vehicle")

        self.assertRedirects(response, reverse("imports:preview"))
        preview = self.client.get(reverse("imports:preview"))
        self.assertContains(preview, "активным тарифом")
        self.assertEqual(self.client.session["rentup_import_preview"]["valid"], [])
        self.assertFalse(Vehicle.objects.filter(vin="TEST0000000000401").exists())

        rows = [{
            "_line": 2,
            "registration_number": "А300АА43",
            "vin": "TEST0000000000401",
            "make": "Тест",
            "model": "Готовый",
            "vehicle_class": "economy",
            "tariff_name": tariff.name,
            "mileage": 100,
            "fuel_level": "80.00",
            "status": Vehicle.Status.READY,
        }]
        created, skipped, rejected = confirm_import(
            "vehicle",
            rows,
            file_hash=sha256(b"bypass-inactive-tariff").hexdigest(),
            actor=self.admin,
        )
        self.assertEqual(created, [])
        self.assertEqual(skipped, [])
        self.assertIn("активным тарифом", rejected[0]["reason"])
        self.assertFalse(Vehicle.objects.filter(vin="TEST0000000000401").exists())

    def test_vehicle_import_allows_maintenance_status_with_inactive_tariff(self):
        tariff = Tariff.objects.create(
            name="Неактивный тариф обслуживания",
            vehicle_class="economy",
            daily_rate="3500.00",
            hourly_rate="150.00",
            is_active=False,
        )
        content = (
            "registration_number,vin,make,model,vehicle_class,tariff_name,mileage,fuel_level,status\n"
            f"А301АА43,TEST0000000000402,Тест,В ремонте,economy,{tariff.name},100,80,maintenance\n"
        )

        response = self.upload(content, name="vehicles.csv", entity="vehicle")

        self.assertRedirects(response, reverse("imports:preview"))
        preview = self.client.get(reverse("imports:preview"))
        self.assertEqual(
            len(self.client.session["rentup_import_preview"]["valid"]),
            1,
        )
        preview_data = self.client.session["rentup_import_preview"]
        confirm = self.client.post(
            reverse("imports:confirm"),
            {"file_hash": preview_data["file_hash"]},
        )
        self.assertRedirects(confirm, reverse("imports:preview"))
        self.assertTrue(
            Vehicle.objects.filter(
                vin="TEST0000000000402",
                status=Vehicle.Status.MAINTENANCE,
            ).exists()
        )

    def test_vehicle_file_duplicates_are_detected_by_registration_and_vin(self):
        tariff = Tariff.objects.create(
            name="Тариф нормализации дублей",
            vehicle_class="economy",
            daily_rate="3500.00",
            hourly_rate="150.00",
        )
        content = (
            "registration_number,vin,make,model,vehicle_class,tariff_name,mileage,fuel_level,status\n"
            f"А400АА43,TEST0000000000403,Тест,Первый,economy,{tariff.name},100,80,maintenance\n"
            f"а 400-аА43,TEST0000000000404,Тест,Повтор номера,economy,{tariff.name},100,80,maintenance\n"
            f"А401АА43,test-0000000000403,Тест,Повтор VIN,economy,{tariff.name},100,80,maintenance\n"
        )

        response = self.upload(content, name="vehicles.csv", entity="vehicle")

        self.assertRedirects(response, reverse("imports:preview"))
        preview = self.client.get(reverse("imports:preview"))
        session_preview = self.client.session["rentup_import_preview"]
        self.assertEqual(len(session_preview["valid"]), 1)
        self.assertEqual(len(session_preview["duplicates"]), 2)
        self.assertEqual(
            [duplicate["line"] for duplicate in session_preview["duplicates"]],
            [3, 4],
        )
        self.assertIn("государственный номер", session_preview["duplicates"][0]["field"])
        self.assertIn("VIN", session_preview["duplicates"][1]["field"])
        self.assertContains(preview, "Повтор")

    def test_vehicle_database_duplicates_are_normalized_independently(self):
        tariff = Tariff.objects.create(
            name="Тариф проверки базы",
            vehicle_class="economy",
            daily_rate="3500.00",
            hourly_rate="150.00",
        )
        create_vehicle(
            registration_number="А302АА43",
            vin="TEST0000000000405",
            make="Тест",
            model="В базе",
            vehicle_class="economy",
            tariff_id=tariff.pk,
            status=Vehicle.Status.MAINTENANCE,
        )
        content = (
            "registration_number,vin,make,model,vehicle_class,tariff_name,mileage,fuel_level,status\n"
            f"а 302-аА43,TEST0000000000406,Тест,Повтор номера,economy,{tariff.name},100,80,maintenance\n"
            f"А303АА43,test-0000000000405,Тест,Повтор VIN,economy,{tariff.name},100,80,maintenance\n"
        )

        response = self.upload(content, name="vehicles.csv", entity="vehicle")

        self.assertRedirects(response, reverse("imports:preview"))
        preview = self.client.get(reverse("imports:preview"))
        session_preview = self.client.session["rentup_import_preview"]
        self.assertEqual(session_preview["valid"], [])
        self.assertEqual(len(session_preview["duplicates"]), 2)
        self.assertIn("государственный номер", session_preview["duplicates"][0]["field"])
        self.assertIn("VIN", session_preview["duplicates"][1]["field"])
        self.assertContains(preview, "Совпадает")

    def test_customer_cannot_open_import_interface(self):
        self.client.force_login(self.customer)

        response = self.client.get(reverse("imports:upload"))

        self.assertEqual(response.status_code, 403)


class ConcurrentImportTests(TransactionTestCase):
    def test_two_postgresql_imports_of_the_same_file_create_one_batch(self):
        if connection.vendor != "postgresql":
            self.skipTest("Требуется PostgreSQL: тест проверяет advisory lock и конкурентную запись.")
        file_hash = sha256(b"concurrent-tariff-import").hexdigest()
        rows = [{
            "_line": 2,
            "name": "Конкурентный импорт",
            "vehicle_class": "economy",
            "daily_rate": "3000.00",
            "hourly_rate": "120.00",
            "late_fee_per_hour": "0.00",
            "fuel_fee_per_percent": "0.00",
            "is_active": True,
        }]
        barrier = Barrier(2)

        def import_batch():
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                return confirm_import("tariff", rows, file_hash=file_hash)
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(lambda _: import_batch(), range(2)))

        self.assertEqual(sum(len(result[0]) for result in results), 1)
        self.assertEqual(sum(len(result[1]) for result in results), 1)
        self.assertEqual(Tariff.objects.filter(name="Конкурентный импорт").count(), 1)
        self.assertEqual(ImportBatch.objects.filter(file_hash=file_hash).count(), 1)
