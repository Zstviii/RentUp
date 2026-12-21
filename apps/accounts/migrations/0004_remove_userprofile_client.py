from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0003_userprofile_customer_data"),
        ("contracts", "0007_rentalcontract_customer_account"),
    ]

    operations = [
        migrations.RemoveField(
            model_name="userprofile",
            name="client",
        ),
    ]
