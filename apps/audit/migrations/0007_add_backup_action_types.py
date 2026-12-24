from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("audit", "0006_add_bulk_action_types"),
    ]

    operations = [
        migrations.AlterField(
            model_name="auditentry",
            name="action",
            field=models.CharField(
                choices=[
                    ("contract_created", "Создание договора"),
                    ("vehicle_issued", "Выдача автомобиля"),
                    ("vehicle_returned", "Возврат автомобиля"),
                    ("user_registered", "Создание учётной записи"),
                    ("login_success", "Успешный вход"),
                    ("login_failure", "Неуспешный вход"),
                    ("logout", "Выход"),
                    ("profile_updated", "Изменение профиля"),
                    ("password_changed", "Изменение пароля"),
                    ("user_role_changed", "Изменение роли"),
                    ("user_blocked", "Блокировка учётной записи"),
                    ("user_unblocked", "Разблокировка учётной записи"),
                    ("user_verified", "Подтверждение учётной записи"),
                    ("user_corrections_requested", "Запрос исправлений в анкете"),
                    ("historical_profile_data", "Исторические данные профиля"),
                    ("data_imported", "Импорт данных"),
                    ("bulk_vehicle_status", "Массовое состояние автомобилей"),
                    ("bulk_tariff_status", "Массовая активность тарифов"),
                    ("backup_created", "Создание резервной копии"),
                    ("backup_restored", "Восстановление резервной копии"),
                ],
                db_index=True,
                max_length=32,
            ),
        ),
    ]
