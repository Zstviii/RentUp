from django.conf import settings
from django.db import models


class AuditEntry(models.Model):
    class Action(models.TextChoices):
        CONTRACT_CREATED = "contract_created", "Создание договора"
        VEHICLE_ISSUED = "vehicle_issued", "Выдача автомобиля"
        VEHICLE_RETURNED = "vehicle_returned", "Возврат автомобиля"
        USER_REGISTERED = "user_registered", "Создание учётной записи"
        LOGIN_SUCCESS = "login_success", "Успешный вход"
        LOGIN_FAILURE = "login_failure", "Неуспешный вход"
        LOGOUT = "logout", "Выход"
        PROFILE_UPDATED = "profile_updated", "Изменение профиля"
        PASSWORD_CHANGED = "password_changed", "Изменение пароля"
        USER_ROLE_CHANGED = "user_role_changed", "Изменение роли"
        USER_BLOCKED = "user_blocked", "Блокировка учётной записи"
        USER_UNBLOCKED = "user_unblocked", "Разблокировка учётной записи"
        USER_VERIFIED = "user_verified", "Подтверждение учётной записи"
        USER_CORRECTIONS_REQUESTED = (
            "user_corrections_requested",
            "Запрос исправлений в анкете",
        )
        HISTORICAL_PROFILE_DATA = (
            "historical_profile_data",
            "Исторические данные профиля",
        )
        DATA_IMPORTED = "data_imported", "Импорт данных"
        VEHICLE_CREATED = "vehicle_created", "Создание автомобиля"
        VEHICLE_UPDATED = "vehicle_updated", "Изменение автомобиля"
        VEHICLE_DELETED = "vehicle_deleted", "Удаление автомобиля"
        VEHICLE_ARCHIVED = "vehicle_archived", "Архивирование автомобиля"
        VEHICLE_RESTORED = "vehicle_restored", "Восстановление автомобиля"
        TARIFF_CREATED = "tariff_created", "Создание тарифа"
        TARIFF_UPDATED = "tariff_updated", "Изменение тарифа"
        TARIFF_DELETED = "tariff_deleted", "Удаление тарифа"
        BULK_VEHICLE_STATUS = "bulk_vehicle_status", "Массовое состояние автомобилей"
        BULK_TARIFF_STATUS = "bulk_tariff_status", "Массовая активность тарифов"
        BACKUP_CREATED = "backup_created", "Создание резервной копии"
        BACKUP_RESTORED = "backup_restored", "Восстановление резервной копии"

    class Result(models.TextChoices):
        SUCCESS = "success", "Успешно"
        FAILURE = "failure", "Ошибка"

    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    action = models.CharField(max_length=32, choices=Action.choices, db_index=True)
    object_type = models.CharField(max_length=40, db_index=True)
    object_id = models.CharField(max_length=64, blank=True)
    object_label = models.CharField(max_length=200)
    result = models.CharField(
        max_length=12,
        choices=Result.choices,
        default=Result.SUCCESS,
        db_index=True,
    )
    message = models.TextField(blank=True)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="rentup_audit_entries",
    )
    previous_values = models.JSONField(default=dict, blank=True)
    new_values = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ("-created_at", "-pk")
        indexes = [
            models.Index(fields=("object_type", "object_id"), name="audit_object_idx"),
            models.Index(fields=("action", "created_at"), name="audit_action_time_idx"),
        ]

    def __str__(self):
        return f"{self.get_action_display()} — {self.object_label}"
