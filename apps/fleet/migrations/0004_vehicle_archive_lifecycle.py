from django.db import migrations, models
import django.db.models
import django.utils.timezone


def backfill_archive_metadata(apps, schema_editor):
    Vehicle = apps.get_model("fleet", "Vehicle")
    Vehicle.objects.filter(status="archived", archived_at__isnull=True).update(
        archived_at=django.utils.timezone.now(),
        archived_at_is_unknown=True,
        archived_from_status="maintenance",
    )


ARCHIVE_GUARD_SQL = """
CREATE OR REPLACE FUNCTION fleet_guard_vehicle_archive()
RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NEW.status = 'archived' THEN
            NEW.archived_at := COALESCE(NEW.archived_at, transaction_timestamp());
            NEW.archived_from_status := COALESCE(
                NEW.archived_from_status,
                'maintenance'
            );
        END IF;
        RETURN NEW;
    END IF;

    IF NEW.status = 'archived' AND OLD.status <> 'archived' THEN
        IF EXISTS (
            SELECT 1
            FROM contracts_rentalcontract
            WHERE vehicle_id = OLD.id
              AND status IN ('confirmed', 'in_rent')
        ) THEN
            RAISE EXCEPTION 'Cannot archive a vehicle with an active contract.'
                USING ERRCODE = '23514';
        END IF;
        NEW.archived_at := COALESCE(NEW.archived_at, transaction_timestamp());
        NEW.archived_from_status := OLD.status;
    ELSIF OLD.status = 'archived' AND NEW.status <> 'archived' THEN
        IF EXISTS (
            SELECT 1
            FROM contracts_rentalcontract
            WHERE vehicle_id = OLD.id
              AND status IN ('confirmed', 'in_rent')
        ) THEN
            RAISE EXCEPTION 'Cannot restore a vehicle with an active contract.'
                USING ERRCODE = '23514';
        END IF;
        IF NEW.status = 'ready' AND NOT EXISTS (
            SELECT 1
            FROM fleet_tariff
            WHERE id = NEW.tariff_id
              AND is_active
              AND vehicle_class = NEW.vehicle_class
        ) THEN
            RAISE EXCEPTION 'Cannot restore a vehicle with an inactive or mismatched tariff.'
                USING ERRCODE = '23514';
        END IF;
        NEW.archived_at := NULL;
        NEW.archived_at_is_unknown := FALSE;
        NEW.archived_from_status := NULL;
    END IF;

    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER fleet_vehicle_archive_guard
BEFORE INSERT OR UPDATE OF status ON fleet_vehicle
FOR EACH ROW EXECUTE FUNCTION fleet_guard_vehicle_archive();

CREATE OR REPLACE FUNCTION contracts_require_ready_vehicle()
RETURNS trigger AS $$
DECLARE
    vehicle_status text;
BEGIN
    IF NEW.status IN ('confirmed', 'in_rent') THEN
        SELECT status
        INTO vehicle_status
        FROM fleet_vehicle
        WHERE id = NEW.vehicle_id
        FOR UPDATE;

        IF vehicle_status IS DISTINCT FROM 'ready' THEN
            RAISE EXCEPTION 'A blocking contract requires a ready vehicle.'
                USING ERRCODE = '23514';
        END IF;
    END IF;

    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER contract_ready_vehicle_guard
BEFORE INSERT OR UPDATE OF vehicle_id, status ON contracts_rentalcontract
FOR EACH ROW EXECUTE FUNCTION contracts_require_ready_vehicle();
"""

REVERSE_ARCHIVE_GUARD_SQL = """
DROP TRIGGER IF EXISTS contract_ready_vehicle_guard ON contracts_rentalcontract;
DROP FUNCTION IF EXISTS contracts_require_ready_vehicle();
DROP TRIGGER IF EXISTS fleet_vehicle_archive_guard ON fleet_vehicle;
DROP FUNCTION IF EXISTS fleet_guard_vehicle_archive();
"""


def install_archive_guards(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    schema_editor.execute(ARCHIVE_GUARD_SQL)


def uninstall_archive_guards(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    schema_editor.execute(REVERSE_ARCHIVE_GUARD_SQL)


class Migration(migrations.Migration):

    dependencies = [
        ("contracts", "0007_rentalcontract_customer_account"),
        ("fleet", "0003_vehicle_vehicle_status_valid"),
    ]

    operations = [
        migrations.AddField(
            model_name="vehicle",
            name="archived_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="vehicle",
            name="archived_from_status",
            field=models.CharField(
                blank=True,
                choices=[
                    ("ready", "Готов к аренде"),
                    ("maintenance", "На обслуживании"),
                ],
                max_length=20,
                null=True,
            ),
        ),
        migrations.AddField(
            model_name="vehicle",
            name="archived_at_is_unknown",
            field=models.BooleanField(default=False),
        ),
        migrations.RunPython(
            backfill_archive_metadata,
            migrations.RunPython.noop,
        ),
        migrations.AddConstraint(
            model_name="vehicle",
            constraint=models.CheckConstraint(
                condition=(
                    django.db.models.Q(
                        ("archived_at__isnull", False),
                        ("archived_from_status__in", ("ready", "maintenance")),
                        ("archived_from_status__isnull", False),
                        ("status", "archived"),
                    )
                    | django.db.models.Q(
                        ("archived_at__isnull", True),
                        ("archived_at_is_unknown", False),
                        ("archived_from_status__isnull", True),
                        ("status__in", ("ready", "maintenance")),
                    )
                ),
                name="vehicle_archive_metadata_consistent",
            ),
        ),
        migrations.RunPython(
            install_archive_guards,
            uninstall_archive_guards,
        ),
    ]
