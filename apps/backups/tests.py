import tempfile
from datetime import date
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.conf import settings
from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.backups.services import (
    create_backup,
    restore_backup,
    validate_backup,
)
from apps.accounts.models import UserProfile


class BackupServiceTests(TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.override = override_settings(RENTUP_BACKUP_DIR=self.tempdir.name)
        self.override.enable()
        self.original_engine = settings.DATABASES["default"]["ENGINE"]
        settings.DATABASES["default"]["ENGINE"] = "django.db.backends.postgresql"
        self.admin = get_user_model().objects.create_superuser(
            username="backup-admin",
            password="Test-Password-Only-2026!",
            email="backup-admin@example.test",
        )

    def tearDown(self):
        settings.DATABASES["default"]["ENGINE"] = self.original_engine
        self.override.disable()
        self.tempdir.cleanup()

    def mock_pg_dump(self, command, stdout, stderr, env, check):
        stdout.write(b"POSTGRES CUSTOM DUMP TEST")
        class Result:
            returncode = 0
        return Result()

    def test_create_backup_creates_verified_custom_dump(self):
        with patch("apps.backups.services.subprocess.run", side_effect=self.mock_pg_dump):
            path, manifest = create_backup()

        self.assertTrue(path.is_file())
        self.assertEqual(path.stat().st_size, len(b"POSTGRES CUSTOM DUMP TEST"))
        self.assertEqual(manifest["filename"], path.name)

        with patch(
            "apps.backups.services.subprocess.run",
            return_value=type("Result", (), {"returncode": 0, "stdout": b"archive-header"}),
        ):
            validated = validate_backup(path.name)
        self.assertEqual(validated, path)

    def test_damaged_backup_is_rejected(self):
        with patch("apps.backups.services.subprocess.run", side_effect=self.mock_pg_dump):
            path, _ = create_backup()

        path.write_bytes(b"damaged")
        with self.assertRaises(ValidationError):
            validate_backup(path.name)

    def test_restore_creates_pre_restore_backup_before_restore(self):
        with patch("apps.backups.services.subprocess.run", side_effect=self.mock_pg_dump):
            path, _ = create_backup()

        def run(command, stdout=None, stderr=None, env=None, check=False):
            if command[0] == "pg_restore" and "--list" in command:
                return type("Result", (), {"returncode": 0, "stdout": b"archive-header"})()
            if command[0] == "pg_restore":
                return type("Result", (), {"returncode": 0, "stdout": b"", "stderr": b""})()
            stdout.write(b"POSTGRES PRE RESTORE DUMP")
            return type("Result", (), {"returncode": 0, "stdout": b"", "stderr": b""})()

        with patch("apps.backups.services.subprocess.run", side_effect=run):
            pre_restore = restore_backup(path.name)

        self.assertTrue(pre_restore.is_file())
        self.assertIn("pre-restore", pre_restore.name)

    def test_restore_rejects_damaged_backup(self):
        with patch("apps.backups.services.subprocess.run", side_effect=self.mock_pg_dump):
            path, _ = create_backup()
        path.write_bytes(b"damaged")

        with self.assertRaises(ValidationError):
            restore_backup(path.name)

    def test_restore_failure_is_reported_without_confirmation(self):
        self.client.force_login(self.admin)
        response = self.client.post(
            reverse("backups:restore", args=("missing.dump",)),
            {"confirmed": "no"},
        )
        self.assertRedirects(response, reverse("backups:list"))

    def test_administrator_can_open_backup_interface(self):
        self.client.force_login(self.admin)

        response = self.client.get(reverse("backups:list"))

        self.assertEqual(response.status_code, 200)

    def test_customer_cannot_open_backup_interface(self):
        customer = get_user_model().objects.create_user(
            username="backup-customer",
            password="Test-Password-Only-2026!",
        )
        customer.profile.role = UserProfile.Role.CUSTOMER
        customer.profile.driving_license_valid_from = date(2020, 1, 1)
        customer.profile.driving_license_expires_on = date(2030, 1, 1)
        customer.profile.save(
            update_fields=("role", "driving_license_valid_from", "driving_license_expires_on")
        )
        self.client.force_login(customer)

        response = self.client.get(reverse("backups:list"))

        self.assertEqual(response.status_code, 403)
