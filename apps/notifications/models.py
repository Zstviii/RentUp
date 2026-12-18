from django.conf import settings
from django.db import models


class Notification(models.Model):
    class EventType(models.TextChoices):
        CONTRACT_CREATED = "contract_created", "Договор оформлен"
        VEHICLE_ISSUED = "vehicle_issued", "Автомобиль выдан"
        CONTRACT_CLOSED = "contract_closed", "Договор закрыт"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="notifications",
    )
    contract = models.ForeignKey(
        "contracts.RentalContract",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="notifications",
    )
    event_type = models.CharField(max_length=32, choices=EventType.choices)
    title = models.CharField(max_length=160)
    message = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    is_read = models.BooleanField(default=False, db_index=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("-created_at", "-pk")
        indexes = [
            models.Index(
                fields=("user", "is_read", "created_at"),
                name="notif_user_unread_idx",
            ),
        ]

    def __str__(self):
        return f"{self.title} — {self.user.username}"
