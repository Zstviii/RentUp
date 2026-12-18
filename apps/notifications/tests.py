from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import Client, TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import UserProfile
from apps.clients.services import create_client
from apps.contracts.services import create_rental_contract
from apps.fleet.models import Tariff, Vehicle
from apps.notifications.models import Notification
from apps.returns.services import record_issue, record_return

User = get_user_model()
PASSWORD = "Test-Password-Only-2026!"


class NotificationTests(TestCase):
    def setUp(self):
        self.customer = User.objects.create_user(
            username="notification-customer",
            password=PASSWORD,
        )
        self.other_customer = User.objects.create_user(
            username="notification-other",
            password=PASSWORD,
        )
        self.customer.profile.role = UserProfile.Role.CUSTOMER
        self.customer.profile.save(update_fields=("role",))
        self.other_customer.profile.role = UserProfile.Role.CUSTOMER
        self.other_customer.profile.save(update_fields=("role",))

    def test_notification_has_owner_timestamp_and_unread_status(self):
        notification = Notification.objects.create(
            user=self.customer,
            event_type=Notification.EventType.CONTRACT_CREATED,
            title="Договор оформлен",
            message="Договор аренды создан.",
        )

        self.assertIsNotNone(notification.created_at)
        self.assertFalse(notification.is_read)
        self.assertIsNone(notification.read_at)

    def test_notification_list_only_returns_current_users_records(self):
        Notification.objects.create(
            user=self.customer,
            event_type=Notification.EventType.CONTRACT_CREATED,
            title="Личное уведомление",
            message="Собственный договор.",
        )
        Notification.objects.create(
            user=self.other_customer,
            event_type=Notification.EventType.VEHICLE_ISSUED,
            title="Чужое уведомление",
            message="Другой пользователь.",
        )
        self.client.force_login(self.customer)

        response = self.client.get(reverse("notifications:list"))

        self.assertEqual(response.context["unread_count"], 1)
        self.assertContains(response, "Личное уведомление")
        self.assertNotContains(response, "Чужое уведомление")

    def test_mark_all_read_updates_only_the_current_users_notifications(self):
        owned = Notification.objects.create(
            user=self.customer,
            event_type=Notification.EventType.CONTRACT_CREATED,
            title="Своё",
            message="Своё.",
        )
        foreign = Notification.objects.create(
            user=self.other_customer,
            event_type=Notification.EventType.CONTRACT_CREATED,
            title="Чужое",
            message="Чужое.",
        )
        self.client.force_login(self.customer)

        response = self.client.post(reverse("notifications:read_all"))

        owned.refresh_from_db()
        foreign.refresh_from_db()
        self.assertEqual(response.status_code, 302)
        self.assertTrue(owned.is_read)
        self.assertIsNotNone(owned.read_at)
        self.assertFalse(foreign.is_read)

    def test_notifications_remain_after_a_new_login_session(self):
        notification = Notification.objects.create(
            user=self.customer,
            event_type=Notification.EventType.CONTRACT_CLOSED,
            title="Возврат оформлен",
            message="Договор закрыт.",
        )
        self.client.force_login(self.customer)
        self.client.post(reverse("accounts:logout"))

        fresh_browser = Client()
        self.assertTrue(fresh_browser.login(username=self.customer.username, password=PASSWORD))
        response = fresh_browser.get(reverse("notifications:list"))

        self.assertContains(response, notification.title)

    def test_contract_lifecycle_creates_three_notification_types(self):
        client_record = create_client(
            first_name="Уведомляемый",
            last_name="Клиент",
            phone="+70000000991",
            document_type="TEST",
            document_number="NOTIFICATION-CLIENT-01",
            driving_license_number="NOTIFICATION-LIC-01",
            driving_license_expires_on=timezone.localdate() + timedelta(days=365),
        )
        self.customer.profile.client = client_record
        self.customer.profile.save(update_fields=("client",))
        tariff = Tariff.objects.create(
            name="Тариф уведомлений",
            vehicle_class="economy",
            daily_rate=Decimal("3500.00"),
            hourly_rate=Decimal("150.00"),
            late_fee_per_hour=Decimal("300.00"),
            fuel_fee_per_percent=Decimal("50.00"),
        )
        vehicle = Vehicle.objects.create(
            registration_number="NOTICE-01",
            vin="NTFY000000000001",
            make="Тест",
            model="Автомобиль",
            vehicle_class="economy",
            tariff=tariff,
            mileage=1000,
            fuel_level=Decimal("80.00"),
        )
        issued_at = timezone.now().replace(microsecond=0)
        contract = create_rental_contract(
            client_id=client_record.pk,
            vehicle_class="economy",
            starts_at=issued_at - timedelta(hours=1),
            ends_at=issued_at + timedelta(hours=1),
        )
        record_issue(
            contract_id=contract.pk,
            issued_at=issued_at,
            mileage_at_issue=vehicle.mileage,
            fuel_level_at_issue=vehicle.fuel_level,
        )
        record_return(
            contract_id=contract.pk,
            returned_at=issued_at + timedelta(hours=2),
            mileage_at_return=vehicle.mileage + 10,
            fuel_level_at_return=vehicle.fuel_level,
        )

        events = list(
            Notification.objects.filter(user=self.customer)
            .order_by("created_at", "pk")
            .values_list("event_type", flat=True)
        )

        self.assertEqual(
            events,
            [
                Notification.EventType.CONTRACT_CREATED,
                Notification.EventType.VEHICLE_ISSUED,
                Notification.EventType.CONTRACT_CLOSED,
            ],
        )


class NotificationPersistenceTests(TransactionTestCase):
    def test_notification_survives_database_connection_restart(self):
        user = User.objects.create_user(
            username="persistent-notification-user",
            password=PASSWORD,
        )
        notification = Notification.objects.create(
            user=user,
            event_type=Notification.EventType.CONTRACT_CLOSED,
            title="Сохранённое уведомление",
            message="Запись должна читаться после нового подключения к базе.",
        )
        notification_id = notification.pk

        connection.close()

        saved_notification = Notification.objects.get(pk=notification_id)

        self.assertEqual(saved_notification.user_id, user.pk)
        self.assertEqual(saved_notification.title, "Сохранённое уведомление")
