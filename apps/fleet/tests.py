from datetime import timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.test import TestCase
from django.utils import timezone

from apps.clients.services import create_client
from apps.contracts.models import RentalContract
from apps.fleet.models import Tariff, Vehicle
from apps.fleet.services import (
    archive_vehicle,
    create_tariff,
    create_vehicle,
    find_vehicles,
    get_vehicle,
    is_vehicle_ready_for_new_contract,
    update_vehicle,
)


class FleetStorageTests(TestCase):
    def setUp(self):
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
        archived_vehicle = archive_vehicle(vehicle_id=self.vehicle.pk)

        self.assertEqual(archived_vehicle.status, Vehicle.Status.ARCHIVED)
        self.assertFalse(is_vehicle_ready_for_new_contract(vehicle_id=self.vehicle.pk))
        self.assertEqual(
            list(find_vehicles(status=Vehicle.Status.ARCHIVED)),
            [archived_vehicle],
        )

    def test_vehicle_with_confirmed_contract_cannot_be_archived(self):
        client = create_client(
            first_name="Иван",
            last_name="Тестовый",
            phone="+70000000000",
            document_type="passport",
            document_number="CLIENT-001",
            driving_license_number="LICENSE-001",
            driving_license_expires_on=timezone.localdate() + timedelta(days=365),
        )
        starts_at = timezone.now() + timedelta(days=30)
        RentalContract.objects.create(
            client=client,
            vehicle=self.vehicle,
            tariff=self.tariff,
            starts_at=starts_at,
            ends_at=starts_at + timedelta(days=1),
            status=RentalContract.Status.CONFIRMED,
        )

        with self.assertRaises(ValidationError):
            archive_vehicle(vehicle_id=self.vehicle.pk)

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
