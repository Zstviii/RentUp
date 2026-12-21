from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import UserProfile
from apps.clients.forms import ClientFilterForm, ClientForm
from apps.clients.models import Client
from apps.clients.queries import filter_clients
from apps.clients.services import (
    create_client,
    delete_client,
    find_client_by_document,
    get_client,
    list_clients,
    update_client,
)
from apps.contracts.models import RentalContract
from apps.fleet.models import Tariff, Vehicle


class ClientStorageTests(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_user(
            username="client-test-manager",
            password="Test-Password-Only-2026!",
        )
        user.profile.role = UserProfile.Role.MANAGER
        user.profile.save(update_fields=("role",))
        self.client.force_login(user)
        self.client_record = create_client(
            first_name=" Анна ",
            last_name="Иванова",
            phone=" +70000000001 ",
            email="anna@example.test",
            document_type="Passport",
            document_number="AB123456",
            driving_license_number="LIC-001",
            driving_license_expires_on=timezone.localdate() + timedelta(days=365),
        )

    def test_staff_cannot_open_a_client_creation_page(self):
        response = self.client.get("/clients/new/")

        self.assertEqual(response.status_code, 404)

    def test_client_list_does_not_offer_manual_card_creation(self):
        response = self.client.get(reverse("clients:list"))

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "Добавить клиента")
        self.assertNotContains(response, "/clients/new/")

    def test_create_detail_and_document_search_return_saved_client(self):
        saved_client = get_client(client_id=self.client_record.pk)
        found_client = find_client_by_document(
            document_type="passport",
            document_number="ab123456",
        )

        self.assertEqual(saved_client.pk, self.client_record.pk)
        self.assertEqual(found_client.pk, self.client_record.pk)
        self.assertEqual(saved_client.first_name, "Анна")
        self.assertEqual(saved_client.phone, "+70000000001")

    def test_client_list_can_search_name_phone_and_document(self):
        matching_clients = list(list_clients(search="AB123"))
        all_clients = list(list_clients())

        self.assertEqual(
            [client.pk for client in matching_clients],
            [self.client_record.pk],
        )
        self.assertEqual(len(all_clients), 1)

    def test_update_client_persists_profile_changes(self):
        updated_client = update_client(
            client_id=self.client_record.pk,
            first_name="Анна",
            last_name="Петрова",
            phone="+70000000002",
            email="anna.pet@example.test",
            document_type="Passport",
            document_number="AB123456",
            driving_license_number="LIC-001",
            driving_license_expires_on=timezone.localdate() + timedelta(days=730),
        )

        saved_client = get_client(client_id=self.client_record.pk)
        self.assertEqual(updated_client.pk, saved_client.pk)
        self.assertEqual(saved_client.last_name, "Петрова")
        self.assertEqual(saved_client.phone, "+70000000002")

    def test_client_edit_screen_updates_saved_profile(self):
        response = self.client.post(
            reverse("clients:edit", args=[self.client_record.pk]),
            {
                "first_name": "Анна",
                "last_name": "Сидорова",
                "phone": "+70000000004",
                "email": "anna.new@example.test",
                "document_number": "1234-567890",
                "driving_license_number": "1234 567890",
                "driving_license_expires_on": (
                    timezone.localdate() + timedelta(days=365)
                ).isoformat(),
            },
        )

        self.assertEqual(response.status_code, 302)
        saved_client = get_client(client_id=self.client_record.pk)
        self.assertEqual(saved_client.last_name, "Сидорова")
        self.assertEqual(saved_client.phone, "+70000000004")
        self.assertEqual(saved_client.document_type, "Паспорт РФ")
        self.assertEqual(saved_client.document_number, "1234 567890")

    def test_client_search_filters_and_sorting_combine(self):
        create_client(
            first_name="Борис",
            last_name="Яковлев",
            phone="+70000000005",
            document_type="Passport",
            document_number="ZX987654",
            driving_license_number="LIC-005",
            driving_license_expires_on=timezone.localdate() - timedelta(days=1),
        )
        expiry = self.client_record.driving_license_expires_on.isoformat()
        parameters = {
            "q": "AB123",
            "license_status": "valid",
            "license_from": expiry,
            "license_to": expiry,
            "created_from": timezone.localdate().isoformat(),
            "created_to": timezone.localdate().isoformat(),
            "sort_by": "last_name",
            "order": "desc",
        }

        response = self.client.get(reverse("clients:list"), parameters)
        export = self.client.get(reverse("clients:export"), parameters)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["result_count"], 1)
        self.assertContains(response, "Найдено: 1")
        self.assertEqual(export.status_code, 200)
        export_content = export.content.decode("utf-8-sig")
        self.assertIn("Номер документа", export_content)
        self.assertIn("AB123456", export_content)
        self.assertNotIn("ZX987654", export_content)

    def test_client_list_shows_empty_search_results(self):
        response = self.client.get(reverse("clients:list"), {"q": "неизвестный"})

        self.assertContains(response, "По заданным условиям клиенты не найдены")
        self.assertContains(response, "Найдено: 0")

    def test_client_filter_sort_supports_ascending_and_descending(self):
        create_client(
            first_name="Борис",
            last_name="Алексеев",
            phone="+70000000006",
            document_type="Passport",
            document_number="CD123456",
            driving_license_number="LIC-006",
            driving_license_expires_on=timezone.localdate() + timedelta(days=90),
        )

        ascending_form = ClientFilterForm({"sort_by": "last_name", "order": "asc"})
        descending_form = ClientFilterForm({"sort_by": "last_name", "order": "desc"})
        self.assertTrue(ascending_form.is_valid(), ascending_form.errors)
        self.assertTrue(descending_form.is_valid(), descending_form.errors)
        ascending = list(
            filter_clients(ascending_form.cleaned_data).values_list(
                "last_name",
                flat=True,
            )
        )
        descending = list(
            filter_clients(descending_form.cleaned_data).values_list(
                "last_name",
                flat=True,
            )
        )

        self.assertEqual(ascending, list(reversed(descending)))

    def test_duplicate_document_is_rejected_case_insensitively(self):
        with self.assertRaises(ValidationError):
            create_client(
                first_name="Другой",
                last_name="Клиент",
                phone="+70000000003",
                document_type="passport",
                document_number="ab123456",
                driving_license_number="LIC-002",
                driving_license_expires_on=timezone.localdate() + timedelta(days=365),
            )

        self.assertEqual(Client.objects.count(), 1)

    def test_client_can_be_deleted_when_no_contract_references_it(self):
        client_id = self.client_record.pk

        delete_client(client_id=client_id)

        self.assertFalse(Client.objects.filter(pk=client_id).exists())

    def test_client_with_contract_cannot_be_deleted(self):
        tariff = Tariff.objects.create(
            name="Тестовый тариф",
            vehicle_class="economy",
            daily_rate="3500.00",
            hourly_rate="150.00",
        )
        vehicle = Vehicle.objects.create(
            registration_number="Т001ТТ43",
            vin="TEST0000000000001",
            make="Тест",
            model="Автомобиль",
            vehicle_class="economy",
            tariff=tariff,
        )
        starts_at = timezone.now() + timedelta(days=30)
        RentalContract.objects.create(
            client=self.client_record,
            vehicle=vehicle,
            tariff=tariff,
            starts_at=starts_at,
            ends_at=starts_at + timedelta(days=1),
            status=RentalContract.Status.DRAFT,
        )

        with self.assertRaises(ValidationError):
            delete_client(client_id=self.client_record.pk)

        self.assertTrue(Client.objects.filter(pk=self.client_record.pk).exists())

    def test_missing_client_raises_a_clear_model_exception(self):
        with self.assertRaisesRegex(Client.DoesNotExist, "не найден"):
            get_client(client_id=999)


class ClientFormValidationTests(TestCase):
    def test_phone_field_shows_example_as_placeholder_without_help_text(self):
        field = ClientForm.base_fields["phone"]

        self.assertEqual(field.widget.attrs["placeholder"], "+7 (999) 123-45-67")
        self.assertFalse(field.help_text)
        self.assertEqual(ClientForm()["phone"].value(), "+7")

    def client_form_data(self, **overrides):
        data = {
            "first_name": "Анна",
            "last_name": "Иванова",
            "phone": "+7 (999) 123-45-67",
            "email": "anna@example.test",
            "document_number": "12 34 567890",
            "driving_license_number": "12 34 567890",
            "driving_license_expires_on": timezone.localdate().isoformat(),
        }
        data.update(overrides)
        return data

    def test_client_form_accepts_russian_names_and_normalizes_phone_and_license(self):
        form = ClientForm(
            self.client_form_data(
                first_name=" Анна-Мария ",
                phone="+7(999)1234567",
                document_number="1234-567890",
                driving_license_number="1234-567890",
            )
        )

        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data["first_name"], "Анна-Мария")
        self.assertEqual(form.cleaned_data["phone"], "+79991234567")
        self.assertEqual(form.cleaned_data["document_type"], "Паспорт РФ")
        self.assertEqual(form.cleaned_data["document_number"], "1234 567890")
        self.assertEqual(form.cleaned_data["driving_license_number"], "1234 567890")
        self.assertNotIn("document_type", form.fields)

    def test_client_form_rejects_non_russian_names_and_invalid_phone_or_license(self):
        cases = (
            {"first_name": "Anna"},
            {"last_name": "Иванова2"},
            {"phone": "8 (999) 123-45-67"},
            {"phone": "+7 999 123"},
            {"document_number": "AB123456"},
            {"document_number": "123456789"},
            {"driving_license_number": "123 567890"},
            {"driving_license_number": "ABCD 567890"},
        )

        for values in cases:
            with self.subTest(values=values):
                form = ClientForm(self.client_form_data(**values))
                self.assertFalse(form.is_valid())

    def test_client_form_validates_optional_email(self):
        form = ClientForm(self.client_form_data(email="not-an-email"))

        self.assertFalse(form.is_valid())
        self.assertIn("email", form.errors)
