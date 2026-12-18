from django.conf import settings
from django.db import migrations, models
from django.db.models.functions import Lower
import django.db.models.deletion


def add_case_insensitive_username_constraint(apps, schema_editor):
    user_model = apps.get_model("auth", "User")
    constraint = models.UniqueConstraint(
        Lower("username"),
        name="auth_user_username_ci_unique",
    )
    schema_editor.add_constraint(user_model, constraint)


def remove_case_insensitive_username_constraint(apps, schema_editor):
    user_model = apps.get_model("auth", "User")
    constraint = models.UniqueConstraint(
        Lower("username"),
        name="auth_user_username_ci_unique",
    )
    schema_editor.remove_constraint(user_model, constraint)


def assign_existing_roles(apps, schema_editor):
    user_model = apps.get_model("auth", "User")
    profile_model = apps.get_model("accounts", "UserProfile")
    for user in user_model.objects.all().iterator():
        if user.is_superuser:
            role = "administrator"
        elif user.is_staff:
            role = "manager"
            user.is_staff = False
            user.save(update_fields=("is_staff",))
        else:
            role = "customer"
        profile_model.objects.filter(user_id=user.pk).update(role=role)


class Migration(migrations.Migration):
    initial = True

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("clients", "0002_remove_client_client_doc_type_number_uniq_and_more"),
    ]

    operations = [
        migrations.CreateModel(
            name="UserProfile",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "role",
                    models.CharField(
                        choices=[
                            ("administrator", "Администратор"),
                            ("manager", "Руководитель"),
                            ("employee", "Сотрудник"),
                            ("customer", "Клиент"),
                        ],
                        db_index=True,
                        default="customer",
                        max_length=20,
                    ),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("last_activity_at", models.DateTimeField(blank=True, null=True)),
                (
                    "client",
                    models.OneToOneField(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="account",
                        to="clients.client",
                    ),
                ),
                (
                    "user",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="profile",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
        ),
        migrations.RunPython(
            add_case_insensitive_username_constraint,
            remove_case_insensitive_username_constraint,
        ),
        migrations.RunPython(assign_existing_roles, migrations.RunPython.noop),
    ]
