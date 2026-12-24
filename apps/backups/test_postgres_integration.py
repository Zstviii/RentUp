import os
import tempfile
from pathlib import Path
from unittest import skipUnless

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import connection
from django.test import TransactionTestCase, override_settings

from apps.fleet.models import Tariff
from apps.backups.services import create_backup, restore_backup, sha256_file, validate_backup


POSTGRES_INTEGRATION_ENABLED = (
    connection.vendor == "postgresql"
    and getattr(settings, "RENTUP_POSTGRES_INTEGRATION_ENABLED", False)
)


@skipUnless(
    POSTGRES_INTEGRATION_ENABLED,
    "Set explicit dedicated PostgreSQL integration settings to run real pg_dump/pg_restore tests.",
)
class PostgreSQLBackupIntegrationTests(TransactionTestCase):
    def setUp(self):
        test_database_name = settings.DATABASES["default"]["NAME"]
        expected_test_database = f"test_{settings.RENTUP_TEST_POSTGRES_DB_NAME}"
        if test_database_name != expected_test_database:
            self.fail(
                "Refusing PostgreSQL backup integration test outside its dedicated test database."
            )
        if test_database_name == os.environ.get("POSTGRES_DB", "rentup"):
            self.fail("Refusing to run PostgreSQL restore against the configured application database.")

        self.tempdir = tempfile.TemporaryDirectory()
        backup_settings = override_settings(RENTUP_BACKUP_DIR=self.tempdir.name)
        backup_settings.enable()
        self.addCleanup(backup_settings.disable)
        self.addCleanup(self.tempdir.cleanup)

        self.tariff = Tariff.objects.create(
            name=f"Backup integration {self._testMethodName}",
            vehicle_class="economy",
            daily_rate="3500.00",
            hourly_rate="150.00",
        )

    def test_real_dump_manifest_checksum_and_archive_validation(self):
        path, manifest = create_backup(label="integration")

        self.assertTrue(path.is_file())
        self.assertEqual(manifest["filename"], path.name)
        self.assertEqual(manifest["size"], path.stat().st_size)
        self.assertEqual(manifest["sha256"], sha256_file(path))
        self.assertEqual(validate_backup(path.name), path)

    def test_real_dump_rejects_tampering_and_missing_manifest(self):
        path, _ = create_backup(label="tamper")
        with path.open("r+b") as stream:
            stream.seek(-1, os.SEEK_END)
            last_byte = stream.read(1)
            stream.seek(-1, os.SEEK_END)
            stream.write(bytes([last_byte[0] ^ 1]))
        with self.assertRaisesMessage(ValidationError, "Контрольная сумма"):
            validate_backup(path.name)

        second_path, _ = create_backup(label="manifest")
        second_path.with_suffix(".json").unlink()
        with self.assertRaisesMessage(ValidationError, "Манифест резервной копии отсутствует"):
            validate_backup(second_path.name)

    def test_real_restore_recovers_data_and_creates_pre_restore_backup(self):
        original_name = self.tariff.name
        path, _ = create_backup(label="restore")
        Tariff.objects.filter(pk=self.tariff.pk).update(name="Changed after backup")

        pre_restore = restore_backup(path.name, confirmed=True)

        self.tariff.refresh_from_db()
        self.assertEqual(self.tariff.name, original_name)
        self.assertTrue(pre_restore.is_file())
        self.assertIn("pre-restore", pre_restore.name)
        self.assertEqual(validate_backup(pre_restore.name), pre_restore)

    def test_failed_real_restore_keeps_database_unchanged(self):
        original_name = self.tariff.name
        path, _ = create_backup(label="failed-restore")
        Tariff.objects.filter(pk=self.tariff.pk).update(name="Must remain unchanged")
        database = settings.DATABASES["default"]
        original_options = database.get("OPTIONS")
        database["OPTIONS"] = {
            **(original_options or {}),
            "options": "-c default_transaction_read_only=on",
        }
        try:
            with self.assertRaisesMessage(ValidationError, "Восстановление не выполнено"):
                restore_backup(path.name, confirmed=True)
        finally:
            if original_options is None:
                database.pop("OPTIONS", None)
            else:
                database["OPTIONS"] = original_options

        self.tariff.refresh_from_db()
        self.assertEqual(self.tariff.name, "Must remain unchanged")
        self.assertEqual(
            len(list(Path(self.tempdir.name).glob("*pre-restore*.dump"))),
            1,
        )
