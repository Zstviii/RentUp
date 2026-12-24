from django.conf import settings
from django.db import models


class ImportBatch(models.Model):
    class Entity(models.TextChoices):
        TARIFF = "tariff", "Тарифы"
        VEHICLE = "vehicle", "Автомобили"

    entity = models.CharField(max_length=16, choices=Entity.choices)
    file_hash = models.CharField(max_length=64)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="rentup_import_batches",
    )
    created_count = models.PositiveIntegerField(default=0)
    skipped_count = models.PositiveIntegerField(default=0)
    rejected_count = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=("entity", "file_hash"),
                name="import_batch_entity_hash_unique",
            ),
        ]
        ordering = ("-created_at", "-pk")

    def __str__(self):
        return f"{self.get_entity_display()} — {self.file_hash}"
