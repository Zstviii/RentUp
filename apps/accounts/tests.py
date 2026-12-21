from datetime import timedelta
from decimal import Decimal

from django.contrib import admin
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import UserProfile
from apps.audit.models import AuditEntry
from apps.clients.services import create_client
from apps.contracts.models import RentalContract
from apps.fleet.models import Tariff, Vehicle

User = get_user_model()
PASSWORD = "Test-Password-Only-2026!"


def make_user(username, role):
    user = User.objects.create_user(username=username, password=PASSWORD)
    profile = user.profile
    profile.role = role
    profile.save(update_fields=("role",))
    return user


def make_client_record(*, label, actor=None):
    return create_client(
        first_name=f"Клиент {label}",
        last_name=f"Тестовый {label}",
        phone=f"+70000000{label:03d}",
        email=f"client-{label}@example.test",
        document_type="TEST",
        document_number=f"ACCOUNT-TEST-{label:03d}",
        driving_license_number=f"ACCOUNT-LIC-{label:03d}",
        driving_license_expires_on=timezone.localdate() + timedelta(days=365),
        actor=actor,
    )


class AccountAuthenticationTests(TestCase):
    def test_auth_pages_hide_client_and_contract_navigation(self):
        for page_name in ("login", "register"):
            with self.subTest(page_name=page_name):
                response = self.client.get(reverse(f"accounts:{page_name}"))

                self.assertEqual(response.status_code, 200)
                self.assertNotContains(
                    response,
                    f'href="{reverse("clients:list")}"',
                )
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
                "password1": PASSWORD,
                "password2": PASSWORD,
            },
        )

        user = User.objects.get(username="new-customer")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(user.profile.role, UserProfile.Role.CUSTOMER)
        self.assertTrue(user.check_password(PASSWORD))
        self.assertNotEqual(user.password, PASSWORD)
        self.assertTrue(AuditEntry.objects.filter(action=AuditEntry.Action.USER_REGISTERED).exists())

    def test_registration_rejects_case_insensitive_duplicate_login(self):
        User.objects.create_user(username="RentUpUser", password=PASSWORD)

        response = self.client.post(
            reverse("accounts:register"),
            {
                "username": "rentupuser",
                "first_name": "Повтор",
                "last_name": "Логин",
                "email": "duplicate@example.test",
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


class RoleAndDataAccessTests(TestCase):
    def setUp(self):
        self.admin = make_user("role-admin", UserProfile.Role.ADMINISTRATOR)
        self.manager = make_user("role-manager", UserProfile.Role.MANAGER)
        self.employee = make_user("role-employee", UserProfile.Role.EMPLOYEE)
        self.customer = make_user("role-customer", UserProfile.Role.CUSTOMER)
        self.employee_client = make_client_record(label=1, actor=self.employee)
        self.manager_client = make_client_record(label=2, actor=self.manager)
        self.customer.profile.client = self.employee_client
        self.customer.profile.save(update_fields=("client",))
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
            client=self.employee_client,
            owner=self.employee,
        )
        self.manager_contract = self._make_contract(
            client=self.manager_client,
            owner=self.manager,
        )

    def _make_contract(self, *, client, owner):
        starts_at = timezone.now().replace(microsecond=0) + timedelta(days=10)
        return RentalContract.objects.create(
            client=client,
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

    def test_customer_sees_only_linked_client_and_contract(self):
        self.client.force_login(self.customer)

        clients_response = self.client.get(reverse("clients:list"))
        contracts_response = self.client.get(reverse("contracts:list"))
        foreign_contract_response = self.client.get(
            reverse("contracts:detail", args=(self.manager_contract.pk,))
        )

        self.assertEqual(clients_response.context["result_count"], 1)
        self.assertEqual(contracts_response.context["result_count"], 1)
        self.assertEqual(foreign_contract_response.status_code, 404)

    def test_employee_export_excludes_another_users_client(self):
        self.client.force_login(self.employee)

        response = self.client.get(reverse("clients:export"))

        content = response.content.decode("utf-8-sig")
        self.assertIn(self.employee_client.document_number, content)
        self.assertNotIn(self.manager_client.document_number, content)

    def test_employee_cannot_delete_client(self):
        self.client.force_login(self.employee)

        response = self.client.post(
            reverse("clients:delete", args=(self.employee_client.pk,))
        )

        self.assertEqual(response.status_code, 403)

    def test_employee_cannot_open_another_users_contract(self):
        self.client.force_login(self.employee)

        response = self.client.get(
            reverse("contracts:detail", args=(self.manager_contract.pk,))
        )

        self.assertEqual(response.status_code, 404)

    def test_employee_cannot_edit_another_users_client(self):
        self.client.force_login(self.employee)

        response = self.client.post(
            reverse("clients:edit", args=(self.manager_client.pk,)),
            {"first_name": "Несанкционировано"},
        )

        self.assertEqual(response.status_code, 404)

    def test_employee_contract_export_excludes_another_users_contract(self):
        self.client.force_login(self.employee)

        response = self.client.get(reverse("contracts:export"))

        content = response.content.decode("utf-8-sig")
        self.assertIn(f"\n{self.employee_contract.pk},", content)
        self.assertNotIn(f"\n{self.manager_contract.pk},", content)

    def test_manager_can_view_all_client_records(self):
        self.client.force_login(self.manager)

        response = self.client.get(reverse("clients:list"))

        self.assertEqual(response.context["result_count"], 2)

    def test_admin_can_assign_a_new_role(self):
        self.client.force_login(self.admin)

        response = self.client.post(
            reverse("accounts:admin_user_role", args=(self.employee.pk,)),
            {"role": UserProfile.Role.MANAGER, "client": ""},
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
                "client": "",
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
            {"role": UserProfile.Role.MANAGER, "client": ""},
        )

        self.admin.profile.refresh_from_db()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.admin.profile.role, UserProfile.Role.ADMINISTRATOR)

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
