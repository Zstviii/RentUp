from datetime import date

from django.conf import settings
from django.db import models
from django.db.models.functions import Lower


class UserProfile(models.Model):
    class Role(models.TextChoices):
        ADMINISTRATOR = "administrator", "Администратор"
        MANAGER = "manager", "Руководитель"
        EMPLOYEE = "employee", "Сотрудник"
        CUSTOMER = "customer", "Клиент"

    class VerificationStatus(models.TextChoices):
        PENDING = "pending", "Ожидает проверки"
        CORRECTIONS_REQUESTED = "corrections_requested", "Нужны исправления"
        APPROVED = "approved", "Подтверждён"

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="profile",
    )
    role = models.CharField(
        max_length=20,
        choices=Role.choices,
        default=Role.CUSTOMER,
        db_index=True,
    )
    verification_status = models.CharField(
        max_length=24,
        choices=VerificationStatus.choices,
        default=VerificationStatus.APPROVED,
        db_index=True,
    )
    verification_message = models.TextField(blank=True)
    verification_reviewed_at = models.DateTimeField(null=True, blank=True)
    verification_reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="reviewed_customer_profiles",
    )
    phone = models.CharField(max_length=30, blank=True)
    document_type = models.CharField(max_length=50, blank=True)
    document_number = models.CharField(max_length=50, blank=True)
    driving_license_number = models.CharField(max_length=50, blank=True)
    driving_license_valid_from = models.DateField(null=True, blank=True)
    driving_license_expires_on = models.DateField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    last_activity_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                Lower("document_type"),
                Lower("document_number"),
                condition=~models.Q(document_number=""),
                name="profile_document_number_uniq",
            ),
        ]

    def __str__(self):
        return f"{self.user.username} — {self.get_role_display()}"

    def driving_license_covers(self, starts_on: date, ends_on: date) -> bool:
        return (
            self.driving_license_valid_from is not None
            and self.driving_license_valid_from <= starts_on
            and self.driving_license_expires_on is not None
            and self.driving_license_expires_on >= ends_on
        )
