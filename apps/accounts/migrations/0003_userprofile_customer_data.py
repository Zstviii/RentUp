from django.db import migrations, models
from django.db.models.functions import Lower


def copy_client_data_to_profiles(apps, schema_editor):
    UserProfile = apps.get_model("accounts", "UserProfile")
    Client = apps.get_model("clients", "Client")
    database = schema_editor.connection.alias

    for profile in UserProfile.objects.using(database).exclude(client_id=None).iterator():
        try:
            client = Client.objects.using(database).get(pk=profile.client_id)
        except Client.DoesNotExist:
            continue
        profile.phone = client.phone
        profile.document_type = client.document_type
        profile.document_number = client.document_number
        profile.driving_license_number = client.driving_license_number
        profile.driving_license_expires_on = client.driving_license_expires_on
        profile.save(
            using=database,
            update_fields=(
                "phone",
                "document_type",
                "document_number",
                "driving_license_number",
                "driving_license_expires_on",
            ),
        )


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0002_userprofile_verification_message_and_more"),
        ("clients", "0003_client_created_by"),
    ]

    operations = [
        migrations.AddField(
            model_name="userprofile",
            name="phone",
            field=models.CharField(blank=True, max_length=30),
        ),
        migrations.AddField(
            model_name="userprofile",
            name="document_type",
            field=models.CharField(blank=True, max_length=50),
        ),
        migrations.AddField(
            model_name="userprofile",
            name="document_number",
            field=models.CharField(blank=True, max_length=50),
        ),
        migrations.AddField(
            model_name="userprofile",
            name="driving_license_number",
            field=models.CharField(blank=True, max_length=50),
        ),
        migrations.AddField(
            model_name="userprofile",
            name="driving_license_expires_on",
            field=models.DateField(blank=True, null=True),
        ),
        migrations.RunPython(copy_client_data_to_profiles),
        migrations.AddConstraint(
            model_name="userprofile",
            constraint=models.UniqueConstraint(
                Lower("document_type"),
                Lower("document_number"),
                condition=~models.Q(document_number=""),
                name="profile_document_number_uniq",
            ),
        ),
    ]
