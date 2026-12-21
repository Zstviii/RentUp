import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


def migrate_contract_customers(apps, schema_editor):
    AuditEntry = apps.get_model("audit", "AuditEntry")
    UserProfile = apps.get_model("accounts", "UserProfile")
    User = apps.get_model(settings.AUTH_USER_MODEL)
    Client = apps.get_model("clients", "Client")
    RentalContract = apps.get_model("contracts", "RentalContract")
    ContractCharge = apps.get_model("contracts", "ContractCharge")
    ContractService = apps.get_model("contracts", "ContractService")
    RentalIssue = apps.get_model("returns", "RentalIssue")
    RentalReturn = apps.get_model("returns", "RentalReturn")
    ContractEvent = apps.get_model("returns", "ContractEvent")
    database = schema_editor.connection.alias

    profile_by_client = dict(
        UserProfile.objects.using(database)
        .exclude(client_id=None)
        .values_list("client_id", "user_id")
    )
    orphan_client_ids = list(
        Client.objects.using(database)
        .exclude(pk__in=profile_by_client)
        .values_list("pk", flat=True)
    )
    orphan_contract_ids = list(
        RentalContract.objects.using(database)
        .filter(client_id__in=orphan_client_ids)
        .values_list("pk", flat=True)
    )

    if orphan_contract_ids:
        orphan_contract_audits = AuditEntry.objects.using(database).filter(
            object_type="rental_contract",
            object_id__in=[str(contract_id) for contract_id in orphan_contract_ids],
        )
        for entry in list(orphan_contract_audits):
            entry.object_type = "historical_record"
            entry.object_label = f"Историческая операция по договору №{entry.object_id}"
            for values_name in ("previous_values", "new_values"):
                values = getattr(entry, values_name)
                if isinstance(values, dict):
                    values.pop("client_id", None)
                    setattr(entry, values_name, values)
            entry.save(
                using=database,
                update_fields=(
                    "object_type",
                    "object_label",
                    "previous_values",
                    "new_values",
                ),
            )

        ContractCharge.objects.using(database).filter(
            contract_id__in=orphan_contract_ids
        ).delete()
        ContractService.objects.using(database).filter(
            contract_id__in=orphan_contract_ids
        ).delete()
        RentalIssue.objects.using(database).filter(
            contract_id__in=orphan_contract_ids
        ).delete()
        RentalReturn.objects.using(database).filter(
            contract_id__in=orphan_contract_ids
        ).delete()
        ContractEvent.objects.using(database).filter(
            contract_id__in=orphan_contract_ids
        ).delete()
        RentalContract.objects.using(database).filter(
            pk__in=orphan_contract_ids
        ).delete()

    contracts = []
    for contract in (
        RentalContract.objects.using(database)
        .filter(client_id__in=profile_by_client)
        .only("pk", "client_id")
        .iterator()
    ):
        contract.customer_id = profile_by_client[contract.client_id]
        contracts.append(contract)
    if contracts:
        RentalContract.objects.using(database).bulk_update(contracts, ["customer"])

    users_by_id = dict(
        User.objects.using(database)
        .filter(pk__in=profile_by_client.values())
        .values_list("pk", "username")
    )
    for client_id in Client.objects.using(database).values_list("pk", flat=True):
        user_id = profile_by_client.get(client_id)
        entries = AuditEntry.objects.using(database).filter(
            object_type="client",
            object_id=str(client_id),
        )
        for entry in list(entries):
            entry.action = "historical_profile_data"
            if user_id is None:
                entry.object_type = "historical_record"
                entry.object_label = f"Историческая запись профиля №{client_id}"
            else:
                entry.object_type = "user"
                entry.object_id = str(user_id)
                entry.object_label = f"Пользователь {users_by_id[user_id]}"
            entry.save(
                using=database,
                update_fields=("action", "object_type", "object_id", "object_label"),
            )

    for contract in contracts:
        entries = AuditEntry.objects.using(database).filter(
            object_type="rental_contract",
            object_id=str(contract.pk),
        )
        for entry in list(entries):
            for values_name in ("previous_values", "new_values"):
                values = getattr(entry, values_name)
                if isinstance(values, dict) and "client_id" in values:
                    values["customer_id"] = profile_by_client[contract.client_id]
                    values.pop("client_id")
                    setattr(entry, values_name, values)
            entry.save(
                using=database,
                update_fields=("previous_values", "new_values"),
            )

    Client.objects.using(database).filter(pk__in=orphan_client_ids).delete()

    if schema_editor.connection.vendor == "postgresql":
        with schema_editor.connection.cursor() as cursor:
            cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0003_userprofile_customer_data"),
        ("clients", "0003_client_created_by"),
        ("contracts", "0006_rentalcontract_created_by"),
        ("audit", "0003_alter_auditentry_action"),
        ("notifications", "0001_initial"),
        ("returns", "0002_rentalissue_condition_notes_and_more"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="rentalcontract",
            name="customer",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="contracts",
                to=settings.AUTH_USER_MODEL,
                verbose_name="клиент",
            ),
        ),
        migrations.RunPython(migrate_contract_customers),
        migrations.RemoveField(
            model_name="rentalcontract",
            name="client",
        ),
        migrations.AlterField(
            model_name="rentalcontract",
            name="customer",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="contracts",
                to=settings.AUTH_USER_MODEL,
                verbose_name="клиент",
            ),
        ),
    ]
