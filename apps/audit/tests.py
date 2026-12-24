from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.services import record_user_activity
from apps.accounts.models import UserProfile
from apps.audit.models import AuditEntry


class AuditJournalTests(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_user(
            username="audit-test-manager",
            password="Test-Password-Only-2026!",
        )
        user.profile.role = "manager"
        user.profile.save(update_fields=("role",))
        self.client.force_login(user)

    def test_document_numbers_are_redacted_recursively(self):
        from apps.audit.services import record_action

        entry = record_action(
            action=AuditEntry.Action.VEHICLE_UPDATED,
            object_type="vehicle",
            object_label="Тест",
            previous_values={"document_number": "before"},
            new_values={"rows": [{"driving_license_number": "after", "id": 1}]},
        )
        entry.refresh_from_db()
        self.assertEqual(entry.previous_values["document_number"], "[скрыто]")
        self.assertEqual(entry.new_values["rows"], [{"driving_license_number": "[скрыто]", "id": 1}])

    def test_customer_changes_store_previous_and_new_values(self):
        user = get_user_model().objects.create_user(
            username="audit-customer",
            password="test-password-only",
            first_name="Елена",
            last_name="Журналова",
            email="audit@example.test",
        )
        profile = user.profile
        profile.role = UserProfile.Role.CUSTOMER
        profile.verification_status = (
            UserProfile.VerificationStatus.CORRECTIONS_REQUESTED
        )
        profile.verification_message = "Исправьте данные."
        profile.phone = "+70000000077"
        profile.document_type = "Паспорт РФ"
        profile.document_number = "1234 567890"
        profile.driving_license_number = "1234 567891"
        profile.driving_license_valid_from = (
            timezone.localdate() - timedelta(days=3650)
        )
        profile.driving_license_expires_on = timezone.localdate() + timedelta(days=365)
        profile.save()
        self.client.force_login(user)

        self.client.post(
            reverse("accounts:verification"),
            {
                "first_name": "Елена",
                "last_name": "Обновлённая",
                "email": "audit@example.test",
                "phone": "+70000000078",
                "document_number": "1234 567890",
                "driving_license_number": "1234 567891",
                "driving_license_valid_from": (
                    timezone.localdate() - timedelta(days=3600)
                ).isoformat(),
                "driving_license_expires_on": (
                    timezone.localdate() + timedelta(days=730)
                ).isoformat(),
            },
        )

        entry = AuditEntry.objects.get(action=AuditEntry.Action.PROFILE_UPDATED)
        self.assertEqual(entry.actor, user)
        self.assertEqual(entry.result, AuditEntry.Result.SUCCESS)
        self.assertEqual(entry.previous_values["last_name"], "Журналова")
        self.assertEqual(entry.new_values["last_name"], "Обновлённая")
        self.assertEqual(entry.previous_values["phone"], "+70000000077")
        self.assertEqual(entry.new_values["phone"], "+70000000078")
        self.assertEqual(
            entry.previous_values["driving_license_valid_from"],
            (timezone.localdate() - timedelta(days=3650)).isoformat(),
        )
        self.assertEqual(
            entry.new_values["driving_license_valid_from"],
            (timezone.localdate() - timedelta(days=3600)).isoformat(),
        )

    def test_activity_page_filters_saved_entries(self):
        AuditEntry.objects.create(
            action=AuditEntry.Action.PROFILE_UPDATED,
            object_type="user",
            object_label="Пользователь audit-customer",
            previous_values={"last_name": "Журналова"},
            new_values={"last_name": "Обновлённая", "phone": "+70000000079"},
        )

        response = self.client.get(
            reverse("audit:list"),
            {
                "action": AuditEntry.Action.PROFILE_UPDATED,
                "object_type": "user",
                "result": AuditEntry.Result.SUCCESS,
                "q": "audit-customer",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["result_count"], 1)
        self.assertContains(response, "Обновлённая")

    def test_activity_page_paginates_and_preserves_filters(self):
        AuditEntry.objects.bulk_create(
            [
                AuditEntry(
                    action=AuditEntry.Action.USER_REGISTERED,
                    object_type="user",
                    object_label=f"Пользователь paginate-{index}",
                )
                for index in range(26)
            ]
        )

        response = self.client.get(reverse("audit:list"), {"q": "paginate"})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["result_count"], 26)
        self.assertEqual(len(response.context["entries"]), 25)
        self.assertContains(response, "Страница 1 из 2")
        self.assertIn("q=paginate&amp;page=2", response.content.decode())

        second_page = self.client.get(
            reverse("audit:list"),
            {"q": "paginate", "page": 2},
        )

        self.assertEqual(second_page.status_code, 200)
        self.assertEqual(len(second_page.context["entries"]), 1)
        self.assertContains(second_page, "Страница 2 из 2")
        self.assertIn("q=paginate&amp;page=1", second_page.content.decode())

    def test_activity_page_renders_distinct_success_and_failure_results(self):
        AuditEntry.objects.create(
            action=AuditEntry.Action.USER_REGISTERED,
            object_type="user",
            object_label="Пользователь successful-account",
        )
        AuditEntry.objects.create(
            action=AuditEntry.Action.LOGIN_FAILURE,
            object_type="user",
            object_label="Неуспешная попытка входа",
            result=AuditEntry.Result.FAILURE,
        )

        response = self.client.get(reverse("audit:list"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'class="status-pill status-success"')
        self.assertContains(response, 'class="status-pill status-failure"')
        self.assertContains(response, "Успешно")
        self.assertContains(response, "Ошибка")

    def test_activity_page_renders_only_changed_fields_in_plain_language(self):
        AuditEntry.objects.create(
            action=AuditEntry.Action.PROFILE_UPDATED,
            object_type="user",
            object_label="Пользователь audit-customer",
            previous_values={
                "last_name": "Журналова",
                "phone": "+70000000077",
                "driving_license_valid_from": "2016-01-02",
            },
            new_values={
                "last_name": "Обновлённая",
                "phone": "+70000000078",
                "driving_license_valid_from": "2017-02-03",
            },
        )

        response = self.client.get(
            reverse("audit:list"),
            {"action": AuditEntry.Action.PROFILE_UPDATED},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Фамилия")
        self.assertContains(response, "Журналова")
        self.assertContains(response, "Обновлённая")
        self.assertContains(response, "Телефон")
        self.assertContains(response, "Дата выдачи В/У")
        self.assertContains(response, "02.01.2016")
        self.assertContains(response, "03.02.2017")
        self.assertNotContains(response, "last_name")
        self.assertNotContains(response, "first_name")

    def test_bulk_operation_audit_uses_vehicle_and_tariff_labels(self):
        AuditEntry.objects.create(
            action=AuditEntry.Action.BULK_VEHICLE_STATUS,
            object_type="vehicle",
            object_label="Массовое состояние автомобилей",
            new_values={"vehicle_status": "maintenance"},
        )
        AuditEntry.objects.create(
            action=AuditEntry.Action.BULK_TARIFF_STATUS,
            object_type="tariff",
            object_label="Массовая активность тарифов",
            new_values={"tariff_is_active": False},
        )

        response = self.client.get(reverse("audit:list"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Статус автомобиля")
        self.assertContains(response, "На обслуживании")
        self.assertContains(response, "Активность тарифа")
        self.assertContains(response, "Неактивен")

    def test_login_activity_does_not_show_username_as_a_change(self):
        entry = record_user_activity(
            action=AuditEntry.Action.LOGIN_SUCCESS,
            username="audit-test-manager",
        )

        self.assertEqual(entry.new_values, {})

        AuditEntry.objects.create(
            action=AuditEntry.Action.LOGIN_SUCCESS,
            object_type="user",
            object_label="Пользователь audit-test-manager",
            new_values={"username": "audit-test-manager"},
        )

        response = self.client.get(reverse("audit:list"))

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "<strong>Логин</strong>")
        self.assertNotContains(response, "<strong>Логин:</strong>")

    def test_single_demo_field_has_no_disclosure(self):
        for action in (AuditEntry.Action.LOGIN_SUCCESS, AuditEntry.Action.USER_REGISTERED):
            with self.subTest(action=action):
                AuditEntry.objects.create(
                    action=action,
                    object_type="user",
                    object_label="Демо-аккаунт",
                    new_values={"demo": True},
                )
                response = self.client.get(reverse("audit:list"), {"action": action})
                self.assertContains(response, "<strong>Демо</strong>", count=1)
                self.assertContains(response, "<span>Да</span>", count=1)
                self.assertNotContains(response, "Другие поля")

    def test_removed_field_is_shown_once_without_disclosure(self):
        AuditEntry.objects.create(
            action=AuditEntry.Action.PROFILE_UPDATED,
            object_type="user",
            object_label="Профиль",
            previous_values={"email": "old-address", "first_name": "Иван"},
            new_values={"first_name": "Иван"},
        )
        response = self.client.get(reverse("audit:list"))
        self.assertContains(response, "old-address → удалено", count=1)
        self.assertNotContains(response, "<strong>Имя</strong>")
        self.assertNotContains(response, "Другие поля")

    def test_contract_status_transition_is_visible_before_other_fields(self):
        AuditEntry.objects.create(
            action=AuditEntry.Action.CONTRACT_CREATED,
            object_type="rental_contract",
            object_label="Договор № 123",
            previous_values={"status": "in_rent"},
            new_values={"status": "closed", "estimated_amount": "12000.00"},
        )

        response = self.client.get(
            reverse("audit:list"),
            {"action": AuditEntry.Action.CONTRACT_CREATED},
        )
        html = response.content.decode()

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Статус договора", count=1)
        self.assertContains(response, "В аренде → Закрыт", count=1)
        before, after = html.split("<summary>Другие поля (1)</summary>")
        self.assertIn("В аренде → Закрыт", before)
        self.assertIn("Расчётная сумма", after)

    def test_user_creation_discloses_only_remaining_fields(self):
        AuditEntry.objects.create(
            action=AuditEntry.Action.USER_REGISTERED,
            object_type="user",
            object_label="Пользователь new-account",
            new_values={
                "username": "new-account",
                "demo": True,
                "role": "customer",
            },
        )

        response = self.client.get(
            reverse("audit:list"),
            {"action": AuditEntry.Action.USER_REGISTERED},
        )
        html = response.content.decode()

        self.assertEqual(response.status_code, 200)
        before, after = html.split("<summary>Другие поля (2)</summary>")
        self.assertEqual(before.count('class="audit-change"'), 1)
        self.assertEqual(after.count('class="audit-change"'), 2)
        for label in ("Логин", "Роль", "Демо"):
            self.assertContains(response, f"<strong>{label}</strong>", count=1)

    def test_verification_status_is_shown_once(self):
        AuditEntry.objects.create(
            action=AuditEntry.Action.USER_VERIFIED,
            object_type="user",
            object_label="Пользователь verified-account",
            previous_values={"verification_status": "pending"},
            new_values={"verification_status": "approved", "email": "demo@example.test"},
        )

        response = self.client.get(
            reverse("audit:list"),
            {"action": AuditEntry.Action.USER_VERIFIED},
        )
        self.assertContains(response, "Ожидает проверки → Подтверждён", count=1)
        self.assertContains(response, "Подтверждён", count=1)
