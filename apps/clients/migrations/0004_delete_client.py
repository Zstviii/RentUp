from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0004_remove_userprofile_client"),
        ("clients", "0003_client_created_by"),
        ("contracts", "0007_rentalcontract_customer_account"),
    ]

    operations = [
        migrations.DeleteModel(
            name="Client",
        ),
    ]
