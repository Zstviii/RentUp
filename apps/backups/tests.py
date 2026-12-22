import json
import stat
import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.conf import settings
from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.backups.services import (
    backup_directory,
    create_backup,
    restore_backup,
    validate_backup,
)
from apps.accounts.models import UserProfile
from apps.audit.models import AuditEntry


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
        if command[0] == "pg_restore":
            return type(
                "Result",
                (),
                {"returncode": 0, "stdout": b"archive-list"},
            )()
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
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(path.parent.stat().st_mode), 0o700)

    def test_backup_manifest_is_required_and_must_match_its_file(self):
        with patch("apps.backups.services.subprocess.run", side_effect=self.mock_pg_dump):
            path, _ = create_backup()

        manifest_path = path.with_suffix(".json")
        manifest_path.unlink()
        with self.assertRaisesMessage(ValidationError, "Манифест резервной копии отсутствует"):
            validate_backup(path.name)

        with patch("apps.backups.services.subprocess.run", side_effect=self.mock_pg_dump):
            path, _ = create_backup()
        manifest_path = path.with_suffix(".json")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["filename"] = "other.dump"
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        with self.assertRaisesMessage(ValidationError, "не соответствует файлу"):
            validate_backup(path.name)

    def test_backup_manifest_size_and_digest_are_both_checked(self):
        with patch("apps.backups.services.subprocess.run", side_effect=self.mock_pg_dump):
            path, _ = create_backup()
        manifest_path = path.with_suffix(".json")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["size"] += 1
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        with self.assertRaisesMessage(ValidationError, "Размер резервной копии"):
            validate_backup(path.name)

        manifest["size"] = path.stat().st_size
        manifest["sha256"] = "0" * 64
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        with self.assertRaisesMessage(ValidationError, "Контрольная сумма"):
            validate_backup(path.name)

    def test_backup_rejects_path_traversal_and_backup_without_manifest_on_restore(self):
        with self.assertRaises(ValidationError):
            validate_backup("../outside.dump")

        with patch("apps.backups.services.subprocess.run", side_effect=self.mock_pg_dump):
            path, _ = create_backup()
        path.with_suffix(".json").unlink()
        with self.assertRaises(ValidationError):
            restore_backup(path.name, confirmed=True)

    def test_backup_creation_uses_private_password_env_and_connection_options(self):
        database = settings.DATABASES["default"]
        original_password = database.get("PASSWORD")
        original_options = database.get("OPTIONS")
        database["PASSWORD"] = "test-only-password"
        database["OPTIONS"] = {
            "sslmode": "verify-full",
            "connect_timeout": 8,
            "application_name": "rentup-backup-test",
        }
        try:
            with patch(
                "apps.backups.services.subprocess.run",
                side_effect=self.mock_pg_dump,
            ) as run:
                create_backup()
            commands = [call.args[0] for call in run.call_args_list]
            dump_command = next(command for command in commands if command[0] == "pg_dump")
            env = run.call_args.kwargs["env"]
        finally:
            database["PASSWORD"] = original_password
            if original_options is None:
                database.pop("OPTIONS", None)
            else:
                database["OPTIONS"] = original_options

        self.assertNotIn("test-only-password", dump_command)
        self.assertNotIn("--password", dump_command)
        self.assertEqual(env["PGPASSWORD"], "test-only-password")
        self.assertEqual(env["PGSSLMODE"], "verify-full")
        self.assertEqual(env["PGCONNECT_TIMEOUT"], "8")
        self.assertEqual(env["PGAPPNAME"], "rentup-backup-test")

    def test_restore_uses_database_options_without_exposing_password_in_arguments(self):
        database = settings.DATABASES["default"]
        original_password = database.get("PASSWORD")
        original_options = database.get("OPTIONS")
        database["PASSWORD"] = "restore-test-password"
        database["OPTIONS"] = {"sslmode": "require", "connect_timeout": 5}
        try:
            with patch(
                "apps.backups.services.subprocess.run",
                side_effect=self.mock_pg_dump,
            ) as run:
                path, _ = create_backup()
                restore_backup(path.name, confirmed=True)
            calls = run.call_args_list
            restore_command = next(
                call.args[0]
                for call in calls
                if call.args[0][0] == "pg_restore"
                and "--clean" in call.args[0]
            )
            restore_env = next(
                call.kwargs["env"]
                for call in calls
                if call.args[0] == restore_command
            )
        finally:
            database["PASSWORD"] = original_password
            if original_options is None:
                database.pop("OPTIONS", None)
            else:
                database["OPTIONS"] = original_options

        self.assertIn("--dbname", restore_command)
        self.assertNotIn("restore-test-password", restore_command)
        self.assertEqual(restore_env["PGPASSWORD"], "restore-test-password")
        self.assertEqual(restore_env["PGSSLMODE"], "require")
        self.assertEqual(restore_env["PGCONNECT_TIMEOUT"], "5")

    def test_default_backup_directory_is_outside_the_project(self):
        with override_settings(RENTUP_BACKUP_DIR=None):
            with patch(
                "apps.backups.services.Path.home",
                return_value=Path(self.tempdir.name),
            ):
                directory = backup_directory()

        self.assertNotEqual(directory, Path(settings.BASE_DIR))
        self.assertNotIn(Path(settings.BASE_DIR).resolve(), directory.parents)

    def test_backup_directory_inside_project_is_rejected(self):
        with override_settings(RENTUP_BACKUP_DIR=Path(settings.BASE_DIR) / "backups"):
            with self.assertRaisesMessage(ValidationError, "вне каталога проекта"):
                backup_directory()

    def test_concurrent_backup_creation_never_overwrites_existing_files(self):
        with patch("apps.backups.services.subprocess.run", side_effect=self.mock_pg_dump):
            with ThreadPoolExecutor(max_workers=2) as executor:
                results = list(executor.map(lambda _: create_backup(), range(2)))

        paths = [path for path, _ in results]
        self.assertEqual(len(set(paths)), 2)
        self.assertTrue(all(path.is_file() for path in paths))
        self.assertTrue(all(path.with_suffix(".json").is_file() for path in paths))

    def test_failed_pg_dump_leaves_no_ready_backup(self):
        def failed_dump(command, stdout, stderr, env, check):
            stdout.write(b"partial dump")
            return type("Result", (), {"returncode": 1})()

        with patch("apps.backups.services.subprocess.run", side_effect=failed_dump):
            with self.assertRaisesMessage(ValidationError, "Не удалось создать"):
                create_backup()

        self.assertEqual(list(Path(self.tempdir.name).glob("*.dump")), [])

    def test_invalid_archive_structure_is_not_published(self):
        def invalid_archive(command, stdout, stderr, env, check):
            if command[0] == "pg_dump":
                stdout.write(b"not a custom archive")
                return type("Result", (), {"returncode": 0})()
            return type("Result", (), {"returncode": 1, "stdout": b""})()

        with patch("apps.backups.services.subprocess.run", side_effect=invalid_archive):
            with self.assertRaisesMessage(ValidationError, "Архив повреждён"):
                create_backup()

        self.assertEqual(list(Path(self.tempdir.name).glob("*.dump")), [])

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
            pre_restore = restore_backup(path.name, confirmed=True)

        self.assertTrue(pre_restore.is_file())
        self.assertIn("pre-restore", pre_restore.name)

    def test_restore_rejects_damaged_backup(self):
        with patch("apps.backups.services.subprocess.run", side_effect=self.mock_pg_dump):
            path, _ = create_backup()
        path.write_bytes(b"damaged")

        with self.assertRaises(ValidationError):
            restore_backup(path.name, confirmed=True)

    def test_restore_service_requires_explicit_confirmation(self):
        with self.assertRaisesMessage(ValidationError, "явное подтверждение"):
            restore_backup("does-not-exist.dump")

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

    def test_backup_creation_view_records_successful_action(self):
        self.client.force_login(self.admin)
        path = Path(self.tempdir.name) / "rentup-manual-test.dump"
        manifest = {"size": 20, "sha256": "a" * 64}

        with patch(
            "apps.backups.views.create_backup",
            return_value=(path, manifest),
        ):
            response = self.client.post(reverse("backups:create"))

        self.assertRedirects(response, reverse("backups:list"))
        entry = AuditEntry.objects.get(
            action=AuditEntry.Action.BACKUP_CREATED,
            actor=self.admin,
        )
        self.assertEqual(entry.result, AuditEntry.Result.SUCCESS)
        self.assertEqual(entry.object_id, path.name)

    def test_backup_creation_view_records_failure_reason(self):
        self.client.force_login(self.admin)

        with patch(
            "apps.backups.views.create_backup",
            side_effect=ValidationError("pg_dump не запустился"),
        ):
            response = self.client.post(reverse("backups:create"), follow=True)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "pg_dump не запустился")
        entry = AuditEntry.objects.get(
            action=AuditEntry.Action.BACKUP_CREATED,
            actor=self.admin,
        )
        self.assertEqual(entry.result, AuditEntry.Result.FAILURE)
        self.assertIn("pg_dump", entry.message)

    def test_restore_view_requires_confirmation_and_records_success(self):
        self.client.force_login(self.admin)
        pre_restore = Path(self.tempdir.name) / "rentup-pre-restore-test.dump"

        with patch(
            "apps.backups.views.restore_backup",
            return_value=pre_restore,
        ) as restore:
            response = self.client.post(
                reverse("backups:restore", args=("verified.dump",)),
                {"confirmed": "yes"},
            )

        self.assertRedirects(response, reverse("backups:list"))
        restore.assert_called_once_with("verified.dump", confirmed=True)
        entry = AuditEntry.objects.get(
            action=AuditEntry.Action.BACKUP_RESTORED,
            actor=self.admin,
        )
        self.assertEqual(entry.result, AuditEntry.Result.SUCCESS)
        self.assertEqual(entry.new_values["pre_restore"], pre_restore.name)

    def test_restore_view_records_failure_reason(self):
        self.client.force_login(self.admin)

        with patch(
            "apps.backups.views.restore_backup",
            side_effect=ValidationError("pg_restore завершился ошибкой"),
        ):
            response = self.client.post(
                reverse("backups:restore", args=("verified.dump",)),
                {"confirmed": "yes"},
                follow=True,
            )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "pg_restore завершился ошибкой")
        entry = AuditEntry.objects.get(
            action=AuditEntry.Action.BACKUP_RESTORED,
            actor=self.admin,
        )
        self.assertEqual(entry.result, AuditEntry.Result.FAILURE)
        self.assertIn("pg_restore", entry.message)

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

    def test_restore_confirmation_page_rejects_unverified_backup(self):
        self.client.force_login(self.admin)

        response = self.client.get(
            reverse("backups:restore", args=("missing.dump",))
        )

        self.assertRedirects(response, reverse("backups:list"))
