from datetime import timedelta
from decimal import Decimal

from django.contrib import admin
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.forms import CustomerFilterForm, RegistrationForm
from apps.accounts.models import UserProfile
from apps.audit.models import AuditEntry
from apps.contracts.models import RentalContract
from apps.fleet.models import Tariff, Vehicle
from apps.notifications.models import Notification

User = get_user_model()
PASSWORD = "Test-Password-Only-2026!"


def make_user(username, role):
    user = User.objects.create_user(username=username, password=PASSWORD)
    profile = user.profile
    profile.role = role
    profile.save(update_fields=("role",))
    return user


def make_customer_account(*, label, user=None, verification_status=None):
    if user is None:
        user = User.objects.create_user(
            username=f"test-customer-{label}",
            password=PASSWORD,
            first_name=f"Клиент {label}",
            last_name=f"Тестовый {label}",
            email=f"customer-{label}@example.test",
        )
    profile = user.profile
    profile.role = UserProfile.Role.CUSTOMER
    profile.verification_status = (
        verification_status or UserProfile.VerificationStatus.APPROVED
    )
    profile.phone = f"+70000000{label:03d}"
    profile.document_type = "Паспорт РФ"
    profile.document_number = f"{label:04d} {label:06d}"
    profile.driving_license_number = f"{label:04d} {label + 1:06d}"
    profile.driving_license_valid_from = timezone.localdate() - timedelta(days=3650)
    profile.driving_license_expires_on = timezone.localdate() + timedelta(days=365)
    profile.save(
        update_fields=(
            "role",
            "verification_status",
            "phone",
            "document_type",
            "document_number",
            "driving_license_number",
            "driving_license_valid_from",
            "driving_license_expires_on",
        )
    )
    return user


class DashboardActionVisibilityTests(TestCase):
    def make_approved_customer(self, username):
        return make_customer_account(
            label=1,
            user=make_user(username, UserProfile.Role.CUSTOMER),
        )

    def test_customer_does_not_see_contract_creation_action(self):
        customer = self.make_approved_customer("dashboard-customer")
        self.client.force_login(customer)

        response = self.client.get(reverse("home"))

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "Оформить аренду")
        self.assertNotContains(
            response,
            f'href="{reverse("contracts:create")}"',
        )
        self.assertContains(response, "Посмотреть договоры")

    def test_staff_roles_keep_contract_creation_action(self):
        for role in (
            UserProfile.Role.ADMINISTRATOR,
            UserProfile.Role.MANAGER,
            UserProfile.Role.EMPLOYEE,
        ):
            with self.subTest(role=role):
                user = make_user(f"dashboard-{role}", role)
                self.client.force_login(user)

                response = self.client.get(reverse("home"))

                self.assertEqual(response.status_code, 200)
                self.assertContains(response, "Оформить аренду")
                self.assertContains(
                    response,
                    f'href="{reverse("contracts:create")}"',
                )
                self.assertContains(response, "Новый договор")

    def test_customer_direct_contract_creation_route_remains_forbidden(self):
        customer = self.make_approved_customer("dashboard-direct-customer")
        self.client.force_login(customer)

        response = self.client.get(reverse("contracts:create"))

        self.assertEqual(response.status_code, 403)

    def test_dashboard_contract_navigation_remains_available(self):
        customer = self.make_approved_customer("dashboard-navigation-customer")
        self.client.force_login(customer)

        response = self.client.get(reverse("home"))

        self.assertContains(response, f'href="{reverse("contracts:list")}"')

    def test_customers_do_not_see_vehicle_card_and_cannot_open_fleet(self):
        for label in (1, 2):
            with self.subTest(customer_label=label):
                customer = make_customer_account(
                    label=label,
                    user=make_user(
                        f"dashboard-vehicle-customer-{label}",
                        UserProfile.Role.CUSTOMER,
                    ),
                )
                self.client.force_login(customer)

                response = self.client.get(reverse("home"))

                self.assertEqual(response.status_code, 200)
                self.assertNotContains(response, "Автомобили")
                self.assertNotContains(response, f'href="{reverse("fleet:list")}"')

                fleet_response = self.client.get(reverse("fleet:list"))
                self.assertEqual(fleet_response.status_code, 403)

    def test_staff_roles_keep_vehicle_card_and_fleet_route(self):
        for role in (
            UserProfile.Role.ADMINISTRATOR,
            UserProfile.Role.MANAGER,
            UserProfile.Role.EMPLOYEE,
        ):
            with self.subTest(role=role):
                user = make_user(f"dashboard-vehicle-{role}", role)
                self.client.force_login(user)

                response = self.client.get(reverse("home"))

                self.assertEqual(response.status_code, 200)
                self.assertContains(response, "Автомобили")
                self.assertContains(
                    response,
                    f'href="{reverse("fleet:list")}"',
                )

                fleet_response = self.client.get(reverse("fleet:list"))
                self.assertEqual(fleet_response.status_code, 200)

    def test_import_navigation_is_available_only_to_permitted_roles(self):
        for role in (
            UserProfile.Role.ADMINISTRATOR,
            UserProfile.Role.MANAGER,
            UserProfile.Role.EMPLOYEE,
        ):
            with self.subTest(role=role):
                user = make_user(f"import-navigation-{role}", role)
                self.client.force_login(user)

                response = self.client.get(reverse("home"))

                self.assertEqual(response.status_code, 200)
                self.assertContains(response, "Импорт данных")
                self.assertContains(
                    response,
                    f'href="{reverse("imports:upload")}"',
                )

        customer = self.make_approved_customer("import-navigation-customer")
        self.client.force_login(customer)

        response = self.client.get(reverse("home"))

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "Импорт данных")
        self.assertNotContains(
            response,
            f'href="{reverse("imports:upload")}"',
        )


class AccountAuthenticationTests(TestCase):
    def test_registration_phone_is_prefilled_with_country_code(self):
        response = self.client.get(reverse("accounts:register"))

        self.assertContains(response, 'name="phone"')
        self.assertContains(response, 'value="+7"')
        self.assertContains(response, 'type="tel"')
        self.assertContains(response, 'name="driving_license_valid_from"')

    def test_auth_pages_hide_client_and_contract_navigation(self):
        for page_name in ("login", "register"):
            with self.subTest(page_name=page_name):
                response = self.client.get(reverse(f"accounts:{page_name}"))

                self.assertEqual(response.status_code, 200)
                self.assertNotContains(response, "Клиенты")
                self.assertNotContains(
                    response,
                    f'href="{reverse("contracts:list")}"',
                )

    def test_authenticated_navigation_highlights_contract_section_and_create_action(self):
        user = make_user("navigation-user", UserProfile.Role.ADMINISTRATOR)
        self.client.force_login(user)

        response = self.client.get(reverse("contracts:list"))
        active_contract_link = (
            rf'href="{reverse("contracts:list")}"\s+'
            r'class="nav-current"\s+aria-current="page">Договоры</a>'
        )
        self.assertRegex(
            response.content.decode(),
            active_contract_link,
        )
        self.assertRegex(
            response.content.decode(),
            rf'class="nav-action"\s+href="{reverse("contracts:create")}"',
        )

        response = self.client.get(reverse("contracts:create"))
        active_create_link = (
            r'class="nav-action nav-current"\s+'
            rf'href="{reverse("contracts:create")}"\s+aria-current="page"'
        )
        self.assertRegex(
            response.content.decode(),
            active_create_link,
        )

    def test_registration_creates_customer_with_hashed_password(self):
        response = self.client.post(
            reverse("accounts:register"),
            {
                "username": "new-customer",
                "first_name": "Новый",
                "last_name": "Клиент",
                "email": "new@example.test",
                "phone": "+7 (999) 123-45-67",
                "document_number": "12 34 567890",
                "driving_license_number": "98 76 543210",
                "driving_license_valid_from": (
                    timezone.localdate() - timedelta(days=3650)
                ).isoformat(),
                "driving_license_expires_on": (
                    timezone.localdate() + timedelta(days=365)
                ).isoformat(),
                "password1": PASSWORD,
                "password2": PASSWORD,
            },
        )

        user = User.objects.get(username="new-customer")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse("accounts:verification"))
        self.assertEqual(user.profile.role, UserProfile.Role.CUSTOMER)
        self.assertEqual(
            user.profile.verification_status,
            UserProfile.VerificationStatus.PENDING,
        )
        self.assertEqual(user.profile.phone, "+79991234567")
        self.assertEqual(user.profile.document_type, "Паспорт РФ")
        self.assertEqual(user.profile.document_number, "1234 567890")
        self.assertEqual(
            user.profile.driving_license_valid_from,
            timezone.localdate() - timedelta(days=3650),
        )
        self.assertTrue(user.check_password(PASSWORD))
        self.assertNotEqual(user.password, PASSWORD)
        self.assertTrue(AuditEntry.objects.filter(action=AuditEntry.Action.USER_REGISTERED).exists())
        self.assertFalse(
            AuditEntry.objects.filter(action="client_created").exists()
        )
        self.assertEqual(self.client.session["_auth_user_id"], str(user.pk))

    def test_staff_registration_preserves_current_session(self):
        license_valid_from = timezone.localdate() - timedelta(days=3650)
        license_expires_on = timezone.localdate() + timedelta(days=365)

        for index, role in enumerate(
            (
                UserProfile.Role.ADMINISTRATOR,
                UserProfile.Role.MANAGER,
                UserProfile.Role.EMPLOYEE,
            ),
            start=1,
        ):
            with self.subTest(role=role):
                staff_user = make_user(f"registering-{role}", role)
                self.client.force_login(staff_user)

                response = self.client.post(
                    reverse("accounts:register"),
                    {
                        "username": f"registered-customer-{role}",
                        "first_name": "Новый",
                        "last_name": "Клиент",
                        "email": f"new-{role}@example.test",
                        "phone": f"+7 (999) 123-45-0{index}",
                        "document_number": f"12 34 56789{index}",
                        "driving_license_number": f"98 76 54321{index}",
                        "driving_license_valid_from": license_valid_from.isoformat(),
                        "driving_license_expires_on": license_expires_on.isoformat(),
                        "password1": PASSWORD,
                        "password2": PASSWORD,
                    },
                    follow=True,
                )

                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.redirect_chain[0][0], reverse("home"))
                self.assertEqual(response.wsgi_request.user.pk, staff_user.pk)
                self.assertContains(response, "остались в своей учётной записи")

                registered_customer = User.objects.get(
                    username=f"registered-customer-{role}"
                )
                self.assertEqual(
                    registered_customer.profile.role,
                    UserProfile.Role.CUSTOMER,
                )
                self.assertEqual(
                    registered_customer.profile.verification_status,
                    UserProfile.VerificationStatus.PENDING,
                )

    def test_registration_rejects_future_or_inconsistent_license_dates(self):
        valid_from = timezone.localdate() + timedelta(days=1)
        valid_data = {
            "first_name": "Новый",
            "last_name": "Клиент",
            "email": "new@example.test",
            "phone": "+7 (999) 123-45-67",
            "document_number": "12 34 567890",
            "driving_license_number": "98 76 543210",
            "driving_license_valid_from": valid_from.isoformat(),
            "driving_license_expires_on": (
                valid_from + timedelta(days=365)
            ).isoformat(),
            "password1": PASSWORD,
            "password2": PASSWORD,
        }
        for username, changes, error_field in (
            (
                "future-license",
                {},
                "driving_license_valid_from",
            ),
            (
                "inconsistent-license",
                {
                    "driving_license_valid_from": (
                        timezone.localdate() - timedelta(days=365)
                    ).isoformat(),
                    "driving_license_expires_on": (
                        timezone.localdate() - timedelta(days=366)
                    ).isoformat(),
                },
                "driving_license_expires_on",
            ),
        ):
            with self.subTest(username=username):
                form = RegistrationForm(
                    data={**valid_data, **changes, "username": username}
                )

                self.assertFalse(form.is_valid())
                self.assertIn(error_field, form.errors)

    def test_registration_rejects_case_insensitive_duplicate_login(self):
        User.objects.create_user(username="RentUpUser", password=PASSWORD)

        response = self.client.post(
            reverse("accounts:register"),
            {
                "username": "rentupuser",
                "first_name": "Повтор",
                "last_name": "Логин",
                "email": "duplicate@example.test",
                "phone": "+7 (999) 111-22-33",
                "document_number": "11 11 111111",
                "driving_license_number": "11 11 222222",
                "driving_license_valid_from": (
                    timezone.localdate() - timedelta(days=3650)
                ).isoformat(),
                "driving_license_expires_on": (
                    timezone.localdate() + timedelta(days=365)
                ).isoformat(),
                "password1": PASSWORD,
                "password2": PASSWORD,
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Этот логин уже занят")
        self.assertEqual(User.objects.filter(username__iexact="rentupuser").count(), 1)

    def test_login_accepts_valid_credentials_and_case_insensitive_login(self):
        User.objects.create_user(username="login-customer", password=PASSWORD)

        response = self.client.post(
            reverse("accounts:login"),
            {"username": "LOGIN-CUSTOMER", "password": PASSWORD},
        )

        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.wsgi_request.user.is_authenticated)
        self.assertTrue(
            AuditEntry.objects.filter(action=AuditEntry.Action.LOGIN_SUCCESS).exists()
        )

    def test_login_rejects_incorrect_password(self):
        User.objects.create_user(username="wrong-password", password=PASSWORD)

        response = self.client.post(
            reverse("accounts:login"),
            {"username": "wrong-password", "password": "incorrect-password"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Пожалуйста, введите правильные")
        self.assertTrue(
            AuditEntry.objects.filter(
                action=AuditEntry.Action.LOGIN_FAILURE,
                result=AuditEntry.Result.FAILURE,
            ).exists()
        )

    def test_blocked_user_cannot_login(self):
        user = User.objects.create_user(username="blocked-customer", password=PASSWORD)
        user.is_active = False
        user.save(update_fields=("is_active",))

        response = self.client.post(
            reverse("accounts:login"),
            {"username": "blocked-customer", "password": PASSWORD},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Не удалось войти")
        self.assertTrue(
            AuditEntry.objects.filter(
                action=AuditEntry.Action.LOGIN_FAILURE,
                message__contains="заблокированной",
            ).exists()
        )
        self.assertFalse(response.wsgi_request.user.is_authenticated)

    def test_logout_ends_authenticated_session(self):
        user = make_user("logout-user", UserProfile.Role.EMPLOYEE)
        self.client.force_login(user)

        response = self.client.post(reverse("accounts:logout"))

        self.assertEqual(response.status_code, 302)
        self.assertFalse(response.wsgi_request.user.is_authenticated)
        self.assertTrue(AuditEntry.objects.filter(action=AuditEntry.Action.LOGOUT).exists())

    def test_profile_update_persists_contact_fields(self):
        user = make_user("profile-user", UserProfile.Role.EMPLOYEE)
        self.client.force_login(user)

        response = self.client.post(
            reverse("accounts:profile"),
            {
                "first_name": "Ирина",
                "last_name": "Новая",
                "email": "irina@example.test",
            },
        )

        user.refresh_from_db()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(user.first_name, "Ирина")
        self.assertEqual(user.email, "irina@example.test")

    def test_profile_page_shows_account_summary_and_separate_security_action(self):
        user = make_user("profile-summary", UserProfile.Role.MANAGER)
        self.client.force_login(user)

        response = self.client.get(reverse("accounts:profile"))

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "Настройки аккаунта")
        self.assertNotContains(response, "Управляйте контактными данными")
        self.assertContains(response, "Личные данные")
        self.assertContains(response, "@profile-summary")
        self.assertContains(response, "Руководитель")
        self.assertContains(response, reverse("accounts:password"))

    def test_password_change_replaces_hash_and_keeps_session(self):
        user = make_user("password-user", UserProfile.Role.EMPLOYEE)
        self.client.force_login(user)
        new_password = "New-RentUp-Password-2026!"

        response = self.client.post(
            reverse("accounts:password"),
            {
                "old_password": PASSWORD,
                "new_password1": new_password,
                "new_password2": new_password,
            },
        )

        user.refresh_from_db()
        self.assertEqual(response.status_code, 302)
        self.assertTrue(user.check_password(new_password))
        self.assertNotEqual(user.password, new_password)
        self.assertTrue(self.client.session.get("_auth_user_id"))

    def test_anonymous_user_is_redirected_from_profile(self):
        response = self.client.get(reverse("accounts:profile"))

        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("accounts:login"), response.url)


class CustomerVerificationTests(TestCase):
    def setUp(self):
        self.manager = make_user("verification-manager", UserProfile.Role.MANAGER)
        self.customer = User.objects.create_user(
            username="verification-customer",
            password=PASSWORD,
            first_name="Тест",
            last_name="Клиент",
            email="verify@example.test",
        )
        self.profile = self.customer.profile
        self.profile.verification_status = UserProfile.VerificationStatus.PENDING
        self.profile.phone = "+79991112233"
        self.profile.document_type = "Паспорт РФ"
        self.profile.document_number = "1234 567890"
        self.profile.driving_license_number = "9876 543210"
        self.profile.driving_license_valid_from = (
            timezone.localdate() - timedelta(days=3650)
        )
        self.profile.driving_license_expires_on = (
            timezone.localdate() + timedelta(days=365)
        )
        self.profile.save(
            update_fields=(
                "phone",
                "document_type",
                "document_number",
                "driving_license_number",
                "driving_license_valid_from",
                "driving_license_expires_on",
                "verification_status",
            )
        )

    def test_pending_customer_is_limited_to_verification_and_logout(self):
        self.client.force_login(self.customer)

        response = self.client.get(reverse("accounts:customers"))
        status_response = self.client.get(reverse("accounts:verification"))

        self.assertRedirects(response, reverse("accounts:verification"))
        self.assertEqual(status_response.status_code, 200)
        self.assertContains(status_response, "Ожидает проверки")
        self.assertNotContains(status_response, reverse("contracts:list"))

    def test_manager_can_see_and_approve_registration(self):
        self.client.force_login(self.manager)

        queue_response = self.client.get(reverse("accounts:verification_queue"))
        approval_response = self.client.post(
            reverse("accounts:approve_customer", args=[self.customer.pk])
        )

        self.profile.refresh_from_db()
        self.assertEqual(queue_response.status_code, 200)
        self.assertContains(queue_response, "verification-customer")
        self.assertEqual(approval_response.status_code, 302)
        self.assertEqual(
            self.profile.verification_status,
            UserProfile.VerificationStatus.APPROVED,
        )
        self.assertTrue(
            AuditEntry.objects.filter(action=AuditEntry.Action.USER_VERIFIED).exists()
        )

    def test_manager_cannot_approve_without_license_start_date(self):
        self.profile.driving_license_valid_from = None
        self.profile.save(update_fields=("driving_license_valid_from",))
        self.client.force_login(self.manager)

        response = self.client.post(
            reverse("accounts:approve_customer", args=[self.customer.pk])
        )

        self.profile.refresh_from_db()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            self.profile.verification_status,
            UserProfile.VerificationStatus.PENDING,
        )

    def test_manager_can_request_customer_corrections(self):
        self.client.force_login(self.manager)

        response = self.client.post(
            reverse(
                "accounts:request_customer_corrections",
                args=[self.customer.pk],
            ),
            {"message": "Проверьте номер паспорта."},
        )

        self.profile.refresh_from_db()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            self.profile.verification_status,
            UserProfile.VerificationStatus.CORRECTIONS_REQUESTED,
        )
        self.assertEqual(
            self.profile.verification_message,
            "Проверьте номер паспорта.",
        )
        self.assertTrue(
            AuditEntry.objects.filter(
                action=AuditEntry.Action.USER_CORRECTIONS_REQUESTED
            ).exists()
        )

    def test_manager_can_request_corrections_for_missing_license_start_date(self):
        self.profile.driving_license_valid_from = None
        self.profile.save(update_fields=("driving_license_valid_from",))
        self.client.force_login(self.manager)

        response = self.client.post(
            reverse(
                "accounts:request_customer_corrections",
                args=[self.customer.pk],
            ),
            {"message": "Укажите дату начала действия В/У."},
        )

        self.profile.refresh_from_db()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            self.profile.verification_status,
            UserProfile.VerificationStatus.CORRECTIONS_REQUESTED,
        )

    def test_employee_cannot_open_registration_verification_queue(self):
        employee = make_user("verification-employee", UserProfile.Role.EMPLOYEE)
        self.client.force_login(employee)
        self.client.raise_request_exception = False

        response = self.client.get(reverse("accounts:verification_queue"))

        self.assertEqual(response.status_code, 403)

    def test_customer_can_correct_requested_data_and_resubmit(self):
        self.profile.verification_status = (
            UserProfile.VerificationStatus.CORRECTIONS_REQUESTED
        )
        self.profile.verification_message = "Проверьте номер телефона."
        self.profile.save(update_fields=("verification_status", "verification_message"))
        self.client.force_login(self.customer)

        response = self.client.post(
            reverse("accounts:verification"),
            {
                "first_name": "Новый",
                "last_name": "Клиент",
                "email": "new-verify@example.test",
                "phone": "+7 (999) 444-55-66",
                "document_number": "22 22 222222",
                "driving_license_number": "33 33 333333",
                "driving_license_valid_from": (
                    timezone.localdate() - timedelta(days=3650)
                ).isoformat(),
                "driving_license_expires_on": (
                    timezone.localdate() + timedelta(days=730)
                ).isoformat(),
            },
        )

        self.customer.refresh_from_db()
        self.profile.refresh_from_db()
        self.assertRedirects(response, reverse("accounts:verification"))
        self.assertEqual(self.customer.first_name, "Новый")
        self.assertEqual(self.customer.email, "new-verify@example.test")
        self.assertEqual(self.profile.phone, "+79994445566")
        self.assertEqual(self.profile.document_type, "Паспорт РФ")
        self.assertEqual(self.profile.document_number, "2222 222222")
        self.assertEqual(
            self.profile.driving_license_valid_from,
            timezone.localdate() - timedelta(days=3650),
        )
        self.assertEqual(
            self.profile.verification_status,
            UserProfile.VerificationStatus.PENDING,
        )
        self.assertEqual(self.profile.verification_message, "")

    def test_approved_customer_missing_license_start_is_prompted_to_update(self):
        self.profile.verification_status = UserProfile.VerificationStatus.APPROVED
        self.profile.driving_license_valid_from = None
        self.profile.save(
            update_fields=("verification_status", "driving_license_valid_from")
        )
        self.client.force_login(self.customer)

        protected_response = self.client.get(reverse("contracts:list"))
        verification_response = self.client.get(reverse("accounts:verification"))
        update_response = self.client.post(
            reverse("accounts:verification"),
            {
                "first_name": "Тест",
                "last_name": "Клиент",
                "email": "verify@example.test",
                "phone": "+79991112233",
                "document_number": "1234 567890",
                "driving_license_number": "9876 543210",
                "driving_license_valid_from": (
                    timezone.localdate() - timedelta(days=3650)
                ).isoformat(),
                "driving_license_expires_on": (
                    timezone.localdate() + timedelta(days=365)
                ).isoformat(),
            },
        )

        self.profile.refresh_from_db()
        self.assertRedirects(protected_response, reverse("accounts:verification"))
        self.assertContains(verification_response, "Укажите дату выдачи В/У")
        self.assertRedirects(update_response, reverse("accounts:verification"))
        self.assertEqual(
            self.profile.driving_license_valid_from,
            timezone.localdate() - timedelta(days=3650),
        )
        self.assertEqual(
            self.profile.verification_status,
            UserProfile.VerificationStatus.PENDING,
        )

    def test_customer_profile_updates_change_account_identity(self):
        self.profile.verification_status = UserProfile.VerificationStatus.APPROVED
        self.profile.save(update_fields=("verification_status",))
        self.client.force_login(self.customer)

        response = self.client.post(
            reverse("accounts:profile"),
            {
                "first_name": "Обновлённое",
                "last_name": "Имя",
                "email": "updated@example.test",
            },
        )

        self.customer.refresh_from_db()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.customer.first_name, "Обновлённое")
        self.assertEqual(self.customer.last_name, "Имя")
        self.assertEqual(self.customer.email, "updated@example.test")


class RoleAndDataAccessTests(TestCase):
    def setUp(self):
        self.admin = make_user("role-admin", UserProfile.Role.ADMINISTRATOR)
        self.manager = make_user("role-manager", UserProfile.Role.MANAGER)
        self.employee = make_user("role-employee", UserProfile.Role.EMPLOYEE)
        self.customer = make_customer_account(label=1)
        self.manager_customer = make_customer_account(label=2)
        self.tariff = Tariff.objects.create(
            name="Тариф разграничения",
            vehicle_class="economy",
            daily_rate=Decimal("3500.00"),
            hourly_rate=Decimal("150.00"),
        )
        self.vehicle = Vehicle.objects.create(
            registration_number="RBAC-001",
            vin="RBACVEHICLE000001",
            make="Тест",
            model="Автомобиль",
            vehicle_class="economy",
            tariff=self.tariff,
        )
        self.employee_contract = self._make_contract(
            customer=self.customer,
            owner=self.employee,
        )
        self.manager_contract = self._make_contract(
            customer=self.manager_customer,
            owner=self.manager,
        )

    def _make_contract(self, *, customer, owner):
        starts_at = timezone.now().replace(microsecond=0) + timedelta(days=10)
        return RentalContract.objects.create(
            customer=customer,
            vehicle=self.vehicle,
            tariff=self.tariff,
            starts_at=starts_at,
            ends_at=starts_at + timedelta(hours=4),
            status=RentalContract.Status.DRAFT,
            created_by=owner,
        )

    def test_manager_can_open_analytics(self):
        self.client.force_login(self.manager)

        response = self.client.get(reverse("analytics:dashboard"))

        self.assertEqual(response.status_code, 200)

    def test_employee_is_denied_analytics(self):
        self.client.force_login(self.employee)

        response = self.client.get(reverse("analytics:dashboard"))

        self.assertEqual(response.status_code, 403)

    def test_customer_cannot_create_contract(self):
        self.client.force_login(self.customer)

        response = self.client.get(reverse("contracts:create"))

        self.assertEqual(response.status_code, 403)

    def test_schedule_respects_contract_owner_and_status(self):
        self.employee_contract.status = RentalContract.Status.CONFIRMED
        self.employee_contract.save()
        self.manager_contract.status = RentalContract.Status.IN_RENT
        self.manager_contract.starts_at += timedelta(days=5)
        self.manager_contract.ends_at += timedelta(days=5)
        self.manager_contract.save()
        self.client.force_login(self.employee)
        response = self.client.get(reverse("home"))
        self.assertEqual(list(response.context["pickups"]), [self.employee_contract])
        self.assertFalse(response.context["returns"])
        self.assertNotContains(response, reverse("contracts:detail", args=[self.manager_contract.pk]))
        self.client.force_login(self.manager)
        response = self.client.get(reverse("home"))
        self.assertEqual(list(response.context["returns"]), [self.manager_contract])
        self.assertContains(response, reverse("contracts:detail", args=[self.employee_contract.pk]))

    def test_dashboard_prioritizes_return_and_only_shows_personal_events(self):
        self.client.force_login(self.customer)
        self.assertContains(self.client.get(reverse("home")), "Активных аренд пока нет")
        self.employee_contract.status = RentalContract.Status.CONFIRMED
        self.employee_contract.save()
        self.assertEqual(self.client.get(reverse("home")).context["current"], self.employee_contract)
        active = self._make_contract(customer=self.customer, owner=self.employee)
        active.status = RentalContract.Status.IN_RENT
        active.starts_at = timezone.now() - timedelta(days=2)
        active.ends_at = timezone.now() - timedelta(hours=1)
        active.save()
        for owner in (self.customer, self.manager_customer):
            Notification.objects.create(
                user=owner, title=f"Событие {owner.pk}",
                event_type=Notification.EventType.VEHICLE_ISSUED, message="Выдача",
            )
        response = self.client.get(reverse("home"))
        self.assertEqual(response.context["current"], active)
        self.assertEqual(response.context["other_rentals"], [self.employee_contract])
        self.assertContains(response, "Срок возврата прошёл")
        self.assertContains(response, f"Событие {self.customer.pk}")
        self.assertNotContains(response, f"Событие {self.manager_customer.pk}")
        self.assertNotContains(response, reverse("contracts:detail", args=[self.manager_contract.pk]))

    def test_customer_has_no_directory_links_or_access(self):
        self.client.force_login(self.customer)
        for url in (
            reverse("accounts:customers"),
            reverse("accounts:customer_export"),
            reverse("accounts:customer_detail", args=(self.customer.pk,)),
            reverse("accounts:customer_detail", args=(self.manager_customer.pk,)),
        ):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 403)
        for url in (
            reverse("home"),
            reverse("accounts:profile"),
            reverse("contracts:list"),
            reverse("contracts:detail", args=(self.employee_contract.pk,)),
        ):
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertNotContains(response, reverse("accounts:customers"))
                self.assertNotContains(response, "Найдите проверенного клиента")
                self.assertContains(response, reverse("accounts:profile"))

    def test_customer_sees_only_own_contracts(self):
        self.client.force_login(self.customer)

        contracts_response = self.client.get(reverse("contracts:list"))
        foreign_contract_response = self.client.get(
            reverse("contracts:detail", args=(self.manager_contract.pk,))
        )

        self.assertEqual(contracts_response.context["result_count"], 1)
        self.assertEqual(foreign_contract_response.status_code, 404)

    def test_employee_export_excludes_another_users_customer(self):
        self.client.force_login(self.employee)

        response = self.client.get(reverse("accounts:customer_export"))

        content = response.content.decode("utf-8-sig")
        self.assertIn("Дата выдачи В/У", content)
        self.assertIn(self.customer.profile.driving_license_valid_from.isoformat(), content)
        self.assertIn(self.customer.profile.document_number, content)
        self.assertNotIn(self.manager_customer.profile.document_number, content)

    def test_valid_license_filter_requires_current_start_and_end_dates(self):
        self.manager_customer.profile.driving_license_valid_from = (
            timezone.localdate() + timedelta(days=1)
        )
        self.manager_customer.profile.save(
            update_fields=("driving_license_valid_from",)
        )
        self.client.force_login(self.manager)

        response = self.client.get(
            reverse("accounts:customers"),
            {"license_status": CustomerFilterForm.LicenseStatus.VALID},
        )

        self.assertEqual(response.context["result_count"], 1)
        self.assertContains(response, "Дата выдачи В/У")
        self.assertContains(response, "Дата окончания В/У")

    def test_license_date_filters_match_issue_and_expiration_dates(self):
        issued_on = timezone.localdate() - timedelta(days=2000)
        expires_on = timezone.localdate() + timedelta(days=200)
        self.manager_customer.profile.driving_license_valid_from = issued_on
        self.manager_customer.profile.driving_license_expires_on = expires_on
        self.manager_customer.profile.save(
            update_fields=(
                "driving_license_valid_from",
                "driving_license_expires_on",
            )
        )
        self.client.force_login(self.manager)

        response = self.client.get(
            reverse("accounts:customers"),
            {
                "license_issued_on": issued_on.isoformat(),
                "license_expires_on": expires_on.isoformat(),
            },
        )

        self.assertEqual(response.context["result_count"], 1)
        self.assertContains(response, self.manager_customer.get_full_name())

    def test_customer_profile_is_read_only_to_employee(self):
        self.client.force_login(self.employee)

        response = self.client.post(
            reverse("accounts:customer_detail", args=(self.customer.pk,)),
            {"first_name": "Изменено"},
        )

        self.assertEqual(response.status_code, 405)

    def test_employee_cannot_open_another_users_contract(self):
        self.client.force_login(self.employee)

        response = self.client.get(
            reverse("contracts:detail", args=(self.manager_contract.pk,))
        )

        self.assertEqual(response.status_code, 404)

    def test_employee_cannot_view_customer_outside_assigned_contracts(self):
        self.client.force_login(self.employee)

        response = self.client.get(
            reverse("accounts:customer_detail", args=(self.manager_customer.pk,)),
        )

        self.assertEqual(response.status_code, 404)

    def test_employee_contract_export_excludes_another_users_contract(self):
        self.client.force_login(self.employee)

        response = self.client.get(reverse("contracts:export"))

        content = response.content.decode("utf-8-sig")
        self.assertIn(f"\n{self.employee_contract.pk},", content)
        self.assertNotIn(f"\n{self.manager_contract.pk},", content)

    def test_manager_can_view_all_customer_accounts(self):
        self.client.force_login(self.manager)

        response = self.client.get(reverse("accounts:customers"))

        self.assertEqual(response.context["result_count"], 2)

    def test_admin_can_assign_a_new_role(self):
        self.client.force_login(self.admin)

        response = self.client.post(
            reverse("accounts:admin_user_role", args=(self.employee.pk,)),
            {"role": UserProfile.Role.MANAGER},
        )

        self.employee.profile.refresh_from_db()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.employee.profile.role, UserProfile.Role.MANAGER)
        self.assertTrue(
            AuditEntry.objects.filter(
                action=AuditEntry.Action.USER_ROLE_CHANGED,
                object_id=str(self.employee.pk),
            ).exists()
        )

    def test_role_change_syncs_django_administrative_flags(self):
        self.employee.is_staff = True
        self.employee.save(update_fields=("is_staff",))
        self.client.force_login(self.admin)

        promote = self.client.post(
            reverse("accounts:admin_user_role", args=(self.employee.pk,)),
            {"role": UserProfile.Role.ADMINISTRATOR},
        )
        self.employee.refresh_from_db()
        self.assertEqual(promote.status_code, 302)
        self.assertTrue(self.employee.is_superuser)
        self.assertTrue(self.employee.is_staff)

        demote = self.client.post(
            reverse("accounts:admin_user_role", args=(self.employee.pk,)),
            {"role": UserProfile.Role.EMPLOYEE},
        )
        self.employee.refresh_from_db()
        self.assertEqual(demote.status_code, 302)
        self.assertFalse(self.employee.is_superuser)
        self.assertFalse(self.employee.is_staff)
        self.employee.profile.refresh_from_db()
        self.assertEqual(self.employee.profile.role, UserProfile.Role.EMPLOYEE)

        self.client.force_login(self.employee)
        self.assertEqual(
            self.client.get(reverse("accounts:admin_users")).status_code,
            403,
        )
        self.assertEqual(self.client.get(reverse("admin:index")).status_code, 302)

    def test_superuser_has_administrator_role_even_with_stale_profile(self):
        self.admin.is_superuser = True
        self.admin.is_staff = True
        self.admin.save(update_fields=("is_superuser", "is_staff"))
        self.admin.profile.role = UserProfile.Role.CUSTOMER
        self.admin.profile.save(update_fields=("role",))
        self.client.force_login(self.admin)

        response = self.client.get(reverse("accounts:admin_users"))

        self.assertEqual(response.status_code, 200)

    def test_admin_can_create_an_employee_account(self):
        self.client.force_login(self.admin)

        response = self.client.post(
            reverse("accounts:admin_user_create"),
            {
                "username": "new-employee",
                "first_name": "Новый",
                "last_name": "Сотрудник",
                "email": "employee@example.test",
                "role": UserProfile.Role.EMPLOYEE,
                "password1": PASSWORD,
                "password2": PASSWORD,
            },
        )

        user = User.objects.get(username="new-employee")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(user.profile.role, UserProfile.Role.EMPLOYEE)

    def test_last_active_administrator_cannot_be_blocked(self):
        self.client.force_login(self.admin)

        response = self.client.post(
            reverse("accounts:admin_user_block", args=(self.admin.pk,))
        )

        self.admin.refresh_from_db()
        self.assertEqual(response.status_code, 302)
        self.assertTrue(self.admin.is_active)
        self.assertTrue(
            AuditEntry.objects.filter(
                action=AuditEntry.Action.USER_BLOCKED,
                result=AuditEntry.Result.FAILURE,
            ).exists()
        )

    def test_last_active_administrator_cannot_lose_role(self):
        self.client.force_login(self.admin)

        response = self.client.post(
            reverse("accounts:admin_user_role", args=(self.admin.pk,)),
            {"role": UserProfile.Role.MANAGER},
        )

        self.admin.profile.refresh_from_db()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.admin.profile.role, UserProfile.Role.ADMINISTRATOR)

    def test_employee_cannot_change_roles_or_gain_administrative_flags(self):
        self.client.force_login(self.employee)
        response = self.client.post(
            reverse("accounts:admin_user_role", args=(self.employee.pk,)),
            {"role": UserProfile.Role.ADMINISTRATOR},
        )
        self.employee.refresh_from_db()
        self.assertEqual(response.status_code, 403)
        self.assertFalse(self.employee.is_superuser)
        self.assertFalse(self.employee.is_staff)

    def test_manager_cannot_open_administrative_user_panel(self):
        self.client.force_login(self.manager)

        response = self.client.get(reverse("accounts:admin_users"))

        self.assertEqual(response.status_code, 403)

    def test_admin_panel_shows_user_statistics_and_search_results(self):
        self.client.force_login(self.admin)

        response = self.client.get(
            reverse("accounts:admin_users"),
            {"q": "role-employee"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["result_count"], 1)
        self.assertContains(response, "Заблокированы")
        self.assertContains(response, "role-employee")

    def test_admin_can_view_a_specific_users_activity_journal(self):
        AuditEntry.objects.create(
            action=AuditEntry.Action.LOGIN_SUCCESS,
            object_type="user",
            object_id=str(self.employee.pk),
            object_label=f"Пользователь {self.employee.username}",
            actor=self.employee,
        )
        self.client.force_login(self.admin)

        response = self.client.get(
            reverse("accounts:admin_user_activity", args=(self.employee.pk,))
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Пользователь role-employee")

    def test_django_admin_does_not_expose_user_deletion(self):
        self.assertFalse(admin.site.is_registered(User))

    def test_account_block_and_unblock_change_login_status(self):
        target = make_user("block-target", UserProfile.Role.EMPLOYEE)
        self.client.force_login(self.admin)

        blocked = self.client.post(
            reverse("accounts:admin_user_block", args=(target.pk,))
        )
        target.refresh_from_db()
        self.assertEqual(blocked.status_code, 302)
        self.assertFalse(target.is_active)

        unblocked = self.client.post(
            reverse("accounts:admin_user_unblock", args=(target.pk,))
        )
        target.refresh_from_db()
        self.assertEqual(unblocked.status_code, 302)
        self.assertTrue(target.is_active)
