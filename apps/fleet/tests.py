from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import UserProfile
from apps.audit.models import AuditEntry
from apps.contracts.models import RentalContract
from apps.fleet.models import Tariff, Vehicle
from apps.fleet.services import (
    archive_vehicle,
    create_tariff,
    create_vehicle,
    find_vehicles,
    get_vehicle,
    is_vehicle_ready_for_new_contract,
    restore_vehicle,
    update_vehicle,
)


class FleetStorageTests(TestCase):
    def setUp(self):
        self.admin = get_user_model().objects.create_superuser(username="fleet-admin")
        self.tariff = create_tariff(
            name="Тестовый тариф",
            vehicle_class="economy",
            daily_rate=Decimal("3500.00"),
            hourly_rate=Decimal("150.00"),
            late_fee_per_hour=Decimal("300.00"),
            fuel_fee_per_percent=Decimal("50.00"),
        )
        self.vehicle = create_vehicle(
            registration_number="Т001ТТ43",
            vin="TEST0000000000001",
            make="Тест",
            model="Седан",
            vehicle_class="economy",
            tariff_id=self.tariff.pk,
            mileage=1000,
            fuel_level=Decimal("80.00"),
        )

    def test_create_tariff_saves_all_supplied_rates(self):
        self.assertEqual(self.tariff.daily_rate, Decimal("3500.00"))
        self.assertEqual(self.tariff.hourly_rate, Decimal("150.00"))
        self.assertEqual(self.tariff.late_fee_per_hour, Decimal("300.00"))
        self.assertEqual(self.tariff.fuel_fee_per_percent, Decimal("50.00"))

    def test_create_and_get_vehicle_return_saved_data(self):
        saved_vehicle = get_vehicle(vehicle_id=self.vehicle.pk)

        self.assertEqual(saved_vehicle.registration_number, "Т001ТТ43")
        self.assertEqual(saved_vehicle.tariff_id, self.tariff.pk)
        self.assertEqual(saved_vehicle.mileage, 1000)

    def test_vehicle_list_supports_search_class_and_status_filters(self):
        create_vehicle(
            registration_number="Т002ТТ43",
            vin="TEST0000000000002",
            make="Лада",
            model="Хэтчбек",
            vehicle_class="economy",
            tariff_id=self.tariff.pk,
            status=Vehicle.Status.MAINTENANCE,
        )

        matching_vehicles = list(
            find_vehicles(
                search="test0000000000002",
                vehicle_class="economy",
                status=Vehicle.Status.MAINTENANCE,
            )
        )

        self.assertEqual(len(matching_vehicles), 1)
        self.assertEqual(matching_vehicles[0].make, "Лада")

    def test_update_vehicle_persists_changes(self):
        updated_vehicle = update_vehicle(
            vehicle_id=self.vehicle.pk,
            registration_number="Т001ТТ43",
            vin="TEST0000000000001",
            make="Тест",
            model="Универсал",
            vehicle_class="economy",
            tariff_id=self.tariff.pk,
            mileage=1200,
            fuel_level=Decimal("75.00"),
            status=Vehicle.Status.READY,
        )

        saved_vehicle = get_vehicle(vehicle_id=self.vehicle.pk)
        self.assertEqual(updated_vehicle.pk, saved_vehicle.pk)
        self.assertEqual(saved_vehicle.model, "Универсал")
        self.assertEqual(saved_vehicle.mileage, 1200)
        self.assertEqual(saved_vehicle.fuel_level, Decimal("75.00"))

    def test_archive_vehicle_removes_it_from_rental_availability(self):
        archived_vehicle = archive_vehicle(vehicle_id=self.vehicle.pk, actor=self.admin)

        self.assertEqual(archived_vehicle.status, Vehicle.Status.ARCHIVED)
        self.assertFalse(is_vehicle_ready_for_new_contract(vehicle_id=self.vehicle.pk))
        self.assertEqual(
            list(find_vehicles(status=Vehicle.Status.ARCHIVED)),
            [archived_vehicle],
        )

    def test_vehicle_with_confirmed_contract_cannot_be_archived(self):
        customer = get_user_model().objects.create_user(
            username="fleet-contract-customer",
            password="Test-Password-Only-2026!",
        )
        customer.profile.role = UserProfile.Role.CUSTOMER
        customer.profile.save(update_fields=("role",))
        starts_at = timezone.now() + timedelta(days=30)
        RentalContract.objects.create(
            customer=customer,
            vehicle=self.vehicle,
            tariff=self.tariff,
            starts_at=starts_at,
            ends_at=starts_at + timedelta(days=1),
            status=RentalContract.Status.CONFIRMED,
        )

        with self.assertRaises(ValidationError):
            archive_vehicle(vehicle_id=self.vehicle.pk, actor=self.admin)

        self.vehicle.refresh_from_db()
        self.assertEqual(self.vehicle.status, Vehicle.Status.READY)

    def test_invalid_vehicle_duplicate_and_tariff_class_are_rejected(self):
        with self.assertRaises(ValidationError):
            create_vehicle(
                registration_number="Т001ТТ43",
                vin="TEST0000000000002",
                make="Другая",
                model="Машина",
                vehicle_class="economy",
                tariff_id=self.tariff.pk,
            )

        suv_tariff = Tariff.objects.create(
            name="Тариф SUV",
            vehicle_class="suv",
            daily_rate=Decimal("5000.00"),
            hourly_rate=Decimal("250.00"),
        )
        with self.assertRaises(ValidationError):
            create_vehicle(
                registration_number="Т003ТТ43",
                vin="TEST0000000000003",
                make="Другая",
                model="Машина",
                vehicle_class="economy",
                tariff_id=suv_tariff.pk,
            )

    def test_missing_vehicle_raises_a_clear_model_exception(self):
        with self.assertRaisesRegex(Vehicle.DoesNotExist, "не найден"):
            get_vehicle(vehicle_id=999)


class VehicleArchiveLifecycleTests(TestCase):
    def setUp(self):
        self.admin = get_user_model().objects.create_superuser(
            username="archive-admin",
        )
        self.manager = get_user_model().objects.create_user(
            username="archive-manager",
        )
        self.manager.profile.role = UserProfile.Role.MANAGER
        self.manager.profile.save(update_fields=("role",))
        self.employee = get_user_model().objects.create_user(
            username="archive-employee",
        )
        self.employee.profile.role = UserProfile.Role.EMPLOYEE
        self.employee.profile.save(update_fields=("role",))
        self.tariff = create_tariff(
            name="Архивный тестовый тариф",
            vehicle_class="economy",
            daily_rate=Decimal("3000.00"),
            hourly_rate=Decimal("120.00"),
        )
        self.vehicle = create_vehicle(
            registration_number="АРХ00143",
            vin="ARCH0000000000001",
            make="Тест",
            model="Архив",
            vehicle_class="economy",
            tariff_id=self.tariff.pk,
        )

    def test_archive_services_reject_unauthorized_actors(self):
        for actor in (None, self.employee):
            for operation in (archive_vehicle, restore_vehicle):
                with self.assertRaises(PermissionDenied):
                    operation(vehicle_id=self.vehicle.pk, actor=actor)

    def test_manager_confirms_both_actions_and_dashboard_tracks_fleet(self):
        self.client.force_login(self.manager)
        for name, count in (("archive_vehicle", 0), ("restore_vehicle", 1)):
            url = reverse("fleet:" + name, args=(self.vehicle.pk,))
            self.assertContains(self.client.get(url + "?q=test"), "?q=test")
            self.assertEqual(self.client.post(url, follow=True).status_code, 200)
            self.assertEqual(self.client.get("/").context["vehicle_count"], count)

    def test_invalid_dates_and_unknown_dates_do_not_match(self):
        archive_vehicle(vehicle_id=self.vehicle.pk, actor=self.manager)
        self.client.force_login(self.manager)
        url = reverse("fleet:archive")
        response = self.client.get(url, {"archived_from": "2026-02-01", "archived_to": "2026-01-01"})
        self.assertContains(response, "Исправьте ошибки")
        self.assertNotContains(response, self.vehicle.vin)
        Vehicle.objects.filter(pk=self.vehicle.pk).update(archived_at_is_unknown=True)
        self.assertNotContains(self.client.get(url, {"archived_from": "2000-01-01"}), self.vehicle.vin)

    def test_employee_and_customer_cannot_post_actions(self):
        customer = get_user_model().objects.create_user(username="archive-viewer")
        customer.profile.role = UserProfile.Role.CUSTOMER
        customer.profile.verification_status = UserProfile.VerificationStatus.APPROVED
        customer.profile.driving_license_valid_from = date(2020, 1, 1)
        customer.profile.save()
        for user in (self.employee, customer):
            self.client.force_login(user)
            self.assertEqual(self.client.get(reverse("fleet:archive")).status_code, 403)
            for name in ("archive_vehicle", "restore_vehicle"):
                url = reverse("fleet:" + name, args=(self.vehicle.pk,))
                self.assertEqual(self.client.post(url).status_code, 403)

    def test_archive_vehicle_successfully(self):
        archived = archive_vehicle(
            vehicle_id=self.vehicle.pk,
            actor=self.admin,
        )
        self.assertEqual(archived.status, Vehicle.Status.ARCHIVED)
        self.assertIsNotNone(archived.archived_at)
        self.assertEqual(
            archived.archived_from_status,
            Vehicle.Status.READY,
        )

    def test_restore_vehicle_successfully(self):
        archive_vehicle(vehicle_id=self.vehicle.pk, actor=self.admin)
        restored = restore_vehicle(
            vehicle_id=self.vehicle.pk,
            actor=self.admin,
        )
        self.assertEqual(restored.status, Vehicle.Status.READY)
        self.assertIsNone(restored.archived_at)

    def test_archive_with_active_contract_is_rejected(self):
        customer = get_user_model().objects.create_user(
            username="archive-customer",
        )
        customer.profile.role = UserProfile.Role.CUSTOMER
        customer.profile.save(update_fields=("role",))
        start = timezone.now() + timedelta(days=5)
        RentalContract.objects.create(
            customer=customer,
            vehicle=self.vehicle,
            tariff=self.tariff,
            starts_at=start,
            ends_at=start + timedelta(days=1),
            status=RentalContract.Status.CONFIRMED,
        )

        with self.assertRaises(ValidationError):
            archive_vehicle(vehicle_id=self.vehicle.pk, actor=self.admin)

        self.vehicle.refresh_from_db()
        self.assertEqual(self.vehicle.status, Vehicle.Status.READY)

    def test_repeat_archive_is_rejected(self):
        archive_vehicle(vehicle_id=self.vehicle.pk, actor=self.admin)

        with self.assertRaisesMessage(ValidationError, "уже находится в архиве"):
            archive_vehicle(vehicle_id=self.vehicle.pk, actor=self.admin)

    def test_restore_with_tariff_conflict_is_rejected(self):
        archive_vehicle(vehicle_id=self.vehicle.pk, actor=self.admin)
        self.tariff.is_active = False
        self.tariff.save(update_fields=("is_active",))

        with self.assertRaises(ValidationError):
            restore_vehicle(vehicle_id=self.vehicle.pk, actor=self.admin)

        self.vehicle.refresh_from_db()
        self.assertEqual(self.vehicle.status, Vehicle.Status.ARCHIVED)

    def test_archive_state_survives_refresh(self):
        archive_vehicle(vehicle_id=self.vehicle.pk, actor=self.admin)

        saved = Vehicle.objects.get(pk=self.vehicle.pk)
        self.assertEqual(saved.status, Vehicle.Status.ARCHIVED)
        self.assertIsNotNone(saved.archived_at)

    def test_archive_and_restore_history_is_saved(self):
        archive_vehicle(vehicle_id=self.vehicle.pk, actor=self.admin)
        restore_vehicle(vehicle_id=self.vehicle.pk, actor=self.admin)

        actions = list(
            AuditEntry.objects.filter(
                object_type="vehicle",
                object_id=str(self.vehicle.pk),
            ).values_list("action", flat=True)
        )
        self.assertIn(AuditEntry.Action.VEHICLE_ARCHIVED, actions)
        self.assertIn(AuditEntry.Action.VEHICLE_RESTORED, actions)

    def test_employee_cannot_archive_or_restore(self):
        self.client.force_login(self.employee)

        archive_response = self.client.get(
            reverse("fleet:archive_vehicle", args=(self.vehicle.pk,))
        )
        restore_response = self.client.get(
            reverse("fleet:restore_vehicle", args=(self.vehicle.pk,))
        )

        self.assertEqual(archive_response.status_code, 403)
        self.assertEqual(restore_response.status_code, 403)

    def test_archived_vehicle_is_absent_from_regular_list(self):
        archive_vehicle(vehicle_id=self.vehicle.pk, actor=self.admin)
        self.client.force_login(self.admin)

        response = self.client.get(reverse("fleet:list"))

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, self.vehicle.registration_number)

    def test_archived_vehicle_is_displayed_in_archive(self):
        archive_vehicle(vehicle_id=self.vehicle.pk, actor=self.admin)
        self.client.force_login(self.manager)

        response = self.client.get(reverse("fleet:archive"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.vehicle.registration_number)


class FleetInterfaceTests(TestCase):
    def setUp(self):
        self.admin = get_user_model().objects.create_superuser(
            username="fleet-admin",
            password="Test-Password-Only-2026!",
            email="fleet-admin@example.test",
        )
        self.customer = get_user_model().objects.create_user(
            username="fleet-customer",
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
        self.tariff = create_tariff(
            name="Эконом тариф",
            vehicle_class="economy",
            daily_rate=Decimal("3000.00"),
            hourly_rate=Decimal("120.00"),
        )

    def test_vehicle_search_controls_and_archive_boundary(self):
        self.client.force_login(self.admin)
        for route in ("fleet:list", "fleet:archive"):
            response = self.client.get(reverse(route), {"vehicle_class": "economy"})
            self.assertContains(response, 'class="form-actions filter-actions"')
            self.assertContains(response, 'class="button button-primary" type="submit">Найти')
            self.assertContains(response, 'value="economy" selected')
        response = self.client.get(reverse("fleet:list"), {"status": "archived"})
        self.assertIn("status", response.context["form"].errors)
        self.assertFalse(response.context["vehicles"].exists())

    def test_vehicle_interface_is_available_to_administrator(self):
        self.client.force_login(self.admin)
        response = self.client.get(reverse("fleet:list"))
        self.assertEqual(response.status_code, 200)
        create_response = self.client.post(
            reverse("fleet:create"),
            {
                "registration_number": "А123БВ43",
                "vin": "TEST0000000000011",
                "make": "Лада",
                "model": "Гранта",
                "vehicle_class": "economy",
                "tariff": self.tariff.pk,
                "mileage": "100",
                "fuel_level": "90",
                "status": Vehicle.Status.READY,
            },
        )
        vehicle = Vehicle.objects.get(vin="TEST0000000000011")
        self.assertRedirects(
            create_response,
            reverse("fleet:detail", args=(vehicle.pk,)),
        )

    def test_customer_cannot_open_vehicle_interface(self):
        self.client.force_login(self.customer)
        self.assertEqual(
            self.client.get(reverse("fleet:list")).status_code,
            403,
        )

    def test_vehicle_update_delete_and_confirmation_route(self):
        vehicle = create_vehicle(
            registration_number="А124БВ43",
            vin="TEST0000000000012",
            make="Лада",
            model="Веста",
            vehicle_class="economy",
            tariff_id=self.tariff.pk,
        )
        self.client.force_login(self.admin)
        response = self.client.post(
            reverse("fleet:detail", args=(vehicle.pk,)),
            {
                "registration_number": "А124БВ43",
                "vin": "TEST0000000000012",
                "make": "Лада",
                "model": "Веста NG",
                "vehicle_class": "economy",
                "tariff": self.tariff.pk,
                "mileage": "150",
                "fuel_level": "85",
                "status": Vehicle.Status.READY,
            },
        )
        self.assertEqual(response.status_code, 302)
        vehicle.refresh_from_db()
        self.assertEqual(vehicle.model, "Веста NG")

        delete_response = self.client.post(
            reverse("fleet:delete", args=(vehicle.pk,))
        )
        self.assertRedirects(delete_response, reverse("fleet:list"))
        self.assertFalse(Vehicle.objects.filter(pk=vehicle.pk).exists())

    def test_tariff_create_update_and_delete_interface(self):
        self.client.force_login(self.admin)
        response = self.client.post(
            reverse("fleet:tariff_create"),
            {
                "name": "Новый эконом",
                "vehicle_class": "economy",
                "daily_rate": "3200.00",
                "hourly_rate": "130.00",
                "late_fee_per_hour": "300.00",
                "fuel_fee_per_percent": "50.00",
                "is_active": "on",
            },
        )
        tariff = Tariff.objects.get(name="Новый эконом")
        self.assertRedirects(
            response,
            reverse("fleet:tariff_detail", args=(tariff.pk,)),
        )

        update = self.client.post(
            reverse("fleet:tariff_detail", args=(tariff.pk,)),
            {
                "name": "Эконом обновлён",
                "vehicle_class": "economy",
                "daily_rate": "3300.00",
                "hourly_rate": "140.00",
                "late_fee_per_hour": "320.00",
                "fuel_fee_per_percent": "55.00",
                "is_active": "on",
            },
        )
        tariff.refresh_from_db()
        self.assertEqual(update.status_code, 302)
        self.assertEqual(tariff.name, "Эконом обновлён")
        self.assertEqual(tariff.daily_rate, Decimal("3300.00"))

        delete = self.client.post(
            reverse("fleet:tariff_delete", args=(tariff.pk,))
        )
        self.assertRedirects(delete, reverse("fleet:tariff_list"))
        self.assertFalse(Tariff.objects.filter(pk=tariff.pk).exists())

    def test_tariff_protected_when_used_by_vehicle(self):
        vehicle = create_vehicle(
            registration_number="А125БВ43",
            vin="TEST0000000000013",
            make="Лада",
            model="Ларгус",
            vehicle_class="economy",
            tariff_id=self.tariff.pk,
        )
        self.client.force_login(self.admin)
        response = self.client.post(
            reverse("fleet:tariff_delete", args=(self.tariff.pk,))
        )
        self.assertEqual(response.status_code, 302)
        self.assertTrue(Tariff.objects.filter(pk=self.tariff.pk).exists())
        self.assertTrue(Vehicle.objects.filter(pk=vehicle.pk).exists())

    def test_customer_cannot_manage_tariffs(self):
        self.client.force_login(self.customer)
        response = self.client.get(reverse("fleet:tariff_list"))
        self.assertEqual(response.status_code, 403)

    def test_bulk_vehicle_status_updates_selected_objects_and_audit(self):
        first = create_vehicle(
            registration_number="А130БВ43",
            vin="TEST0000000000201",
            make="Тест",
            model="Первый",
            vehicle_class="economy",
            tariff_id=self.tariff.pk,
        )
        second = create_vehicle(
            registration_number="А131БВ43",
            vin="TEST0000000000202",
            make="Тест",
            model="Второй",
            vehicle_class="economy",
            tariff_id=self.tariff.pk,
        )
        self.client.force_login(self.admin)

        response = self.client.post(
            reverse("fleet:bulk_vehicle_status"),
            {
                "vehicle_ids": [str(first.pk), str(second.pk)],
                "status": Vehicle.Status.MAINTENANCE,
                "confirmed": "yes",
            },
        )

        self.assertEqual(response.status_code, 200)
        first.refresh_from_db()
        second.refresh_from_db()
        self.assertEqual(first.status, Vehicle.Status.MAINTENANCE)
        self.assertEqual(second.status, Vehicle.Status.MAINTENANCE)
        self.assertContains(response, "Успешно обработано")
        self.assertTrue(
            AuditEntry.objects.filter(
                action=AuditEntry.Action.BULK_VEHICLE_STATUS,
                actor=self.admin,
            ).exists()
        )

    def test_bulk_vehicle_status_rejects_invalid_status(self):
        vehicle = create_vehicle(
            registration_number="А132БВ43",
            vin="TEST0000000000203",
            make="Тест",
            model="Ошибка",
            vehicle_class="economy",
            tariff_id=self.tariff.pk,
        )
        self.client.force_login(self.admin)

        response = self.client.post(
            reverse("fleet:bulk_vehicle_status"),
            {
                "vehicle_ids": [str(vehicle.pk)],
                "status": "unknown",
                "confirmed": "yes",
            },
        )

        self.assertRedirects(response, reverse("fleet:list"))
        vehicle.refresh_from_db()
        self.assertEqual(vehicle.status, Vehicle.Status.READY)
        entry = AuditEntry.objects.get(
            action=AuditEntry.Action.BULK_VEHICLE_STATUS,
            actor=self.admin,
        )
        self.assertEqual(entry.result, AuditEntry.Result.FAILURE)
        self.assertIn("состояние", entry.message)

    def test_bulk_vehicle_status_records_partial_success(self):
        vehicle = create_vehicle(
            registration_number="А134БВ43",
            vin="TEST0000000000205",
            make="Тест",
            model="Частичный результат",
            vehicle_class="economy",
            tariff_id=self.tariff.pk,
        )
        self.client.force_login(self.admin)

        response = self.client.post(
            reverse("fleet:bulk_vehicle_status"),
            {
                "vehicle_ids": [str(vehicle.pk), "999999"],
                "status": Vehicle.Status.MAINTENANCE,
                "confirmed": "yes",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Автомобиль ID 999999")
        vehicle.refresh_from_db()
        self.assertEqual(vehicle.status, Vehicle.Status.MAINTENANCE)
        entry = AuditEntry.objects.get(
            action=AuditEntry.Action.BULK_VEHICLE_STATUS,
            actor=self.admin,
        )
        self.assertEqual(entry.result, AuditEntry.Result.FAILURE)
        self.assertEqual(entry.new_values["rejected"][0]["id"], 999999)

    def test_bulk_vehicle_status_records_fully_rejected_operation(self):
        self.client.force_login(self.admin)

        response = self.client.post(
            reverse("fleet:bulk_vehicle_status"),
            {
                "vehicle_ids": ["999998"],
                "status": Vehicle.Status.MAINTENANCE,
                "confirmed": "yes",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Автомобиль с id=999998 не найден.")
        entry = AuditEntry.objects.get(
            action=AuditEntry.Action.BULK_VEHICLE_STATUS,
            actor=self.admin,
        )
        self.assertEqual(entry.result, AuditEntry.Result.FAILURE)
        self.assertEqual(entry.new_values["success"], [])
        self.assertEqual(entry.new_values["rejected"][0]["id"], 999998)

    def test_invalid_vehicle_status_is_audited_as_failure(self):
        self.client.force_login(self.admin)

        response = self.client.post(
            reverse("fleet:bulk_vehicle_status"),
            {
                "vehicle_ids": ["1"],
                "status": "invalid",
                "confirmed": "yes",
            },
        )

        self.assertRedirects(response, reverse("fleet:list"))
        entry = AuditEntry.objects.get(
            action=AuditEntry.Action.BULK_VEHICLE_STATUS,
            actor=self.admin,
        )
        self.assertEqual(entry.result, AuditEntry.Result.FAILURE)
        self.assertEqual(entry.new_values["vehicle_status"], "invalid")
        self.assertTrue(entry.message)

    def test_customer_cannot_run_bulk_vehicle_operation(self):
        vehicle = create_vehicle(
            registration_number="А133БВ43",
            vin="TEST0000000000204",
            make="Тест",
            model="Запрет",
            vehicle_class="economy",
            tariff_id=self.tariff.pk,
        )
        self.client.force_login(self.customer)

        response = self.client.post(
            reverse("fleet:bulk_vehicle_status"),
            {
                "vehicle_ids": [str(vehicle.pk)],
                "status": Vehicle.Status.MAINTENANCE,
                "confirmed": "yes",
            },
        )

        self.assertEqual(response.status_code, 403)

    def test_bulk_tariff_status_updates_selected_tariffs(self):
        tariff = create_tariff(
            name="Тариф массового отключения",
            vehicle_class="economy",
            daily_rate=Decimal("3500.00"),
            hourly_rate=Decimal("150.00"),
        )
        self.client.force_login(self.admin)

        response = self.client.post(
            reverse("fleet:bulk_tariff_status"),
            {
                "tariff_ids": [str(tariff.pk)],
                "is_active": "false",
                "confirmed": "yes",
            },
        )

        self.assertEqual(response.status_code, 200)
        tariff.refresh_from_db()
        self.assertFalse(tariff.is_active)
        self.assertTrue(
            AuditEntry.objects.filter(
                action=AuditEntry.Action.BULK_TARIFF_STATUS,
                actor=self.admin,
            ).exists()
        )

    def test_bulk_tariff_status_records_partial_success_and_failure(self):
        tariff = create_tariff(
            name="Частичное отключение",
            vehicle_class="economy",
            daily_rate=Decimal("3500.00"),
            hourly_rate=Decimal("150.00"),
        )
        self.client.force_login(self.admin)

        response = self.client.post(
            reverse("fleet:bulk_tariff_status"),
            {
                "tariff_ids": [str(tariff.pk), "999997"],
                "is_active": "false",
                "confirmed": "yes",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Тариф ID 999997")
        tariff.refresh_from_db()
        self.assertFalse(tariff.is_active)
        entry = AuditEntry.objects.get(
            action=AuditEntry.Action.BULK_TARIFF_STATUS,
            actor=self.admin,
        )
        self.assertEqual(entry.result, AuditEntry.Result.FAILURE)
        self.assertEqual(entry.new_values["success"], [tariff.pk])
        self.assertEqual(entry.new_values["rejected"][0]["id"], 999997)

    def test_bulk_tariff_status_accepts_trimmed_case_insensitive_boolean(self):
        tariff = create_tariff(
            name="Тариф нормализации true",
            vehicle_class="economy",
            daily_rate=Decimal("3500.00"),
            hourly_rate=Decimal("150.00"),
        )
        tariff.is_active = False
        tariff.save(update_fields=("is_active",))
        self.client.force_login(self.admin)

        response = self.client.post(
            reverse("fleet:bulk_tariff_status"),
            {
                "tariff_ids": [str(tariff.pk)],
                "is_active": " TRUE ",
                "confirmed": "yes",
            },
        )

        self.assertEqual(response.status_code, 200)
        tariff.refresh_from_db()
        self.assertTrue(tariff.is_active)

    def test_invalid_bulk_tariff_boolean_does_not_change_state_and_is_audited(self):
        tariff = create_tariff(
            name="Тариф строгого boolean",
            vehicle_class="economy",
            daily_rate=Decimal("3500.00"),
            hourly_rate=Decimal("150.00"),
        )
        self.client.force_login(self.admin)

        response = self.client.post(
            reverse("fleet:bulk_tariff_status"),
            {
                "tariff_ids": [str(tariff.pk)],
                "is_active": "perhaps",
                "confirmed": "yes",
            },
        )

        self.assertRedirects(response, reverse("fleet:tariff_list"))
        tariff.refresh_from_db()
        self.assertTrue(tariff.is_active)
        entry = AuditEntry.objects.get(
            action=AuditEntry.Action.BULK_TARIFF_STATUS,
            actor=self.admin,
        )
        self.assertEqual(entry.result, AuditEntry.Result.FAILURE)
        self.assertIn("true или false", entry.message)
        self.assertEqual(entry.new_values["tariff_is_active"], "perhaps")

    def test_customer_cannot_run_bulk_tariff_operation(self):
        self.client.force_login(self.customer)

        response = self.client.post(
            reverse("fleet:bulk_tariff_status"),
            {
                "tariff_ids": [str(self.tariff.pk)],
                "is_active": "false",
                "confirmed": "yes",
            },
        )

        self.assertEqual(response.status_code, 403)
        self.tariff.refresh_from_db()
        self.assertTrue(self.tariff.is_active)
