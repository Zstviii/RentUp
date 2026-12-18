from datetime import date

from django.db import models
from django.conf import settings
from django.db.models.functions import Lower
from django.utils import timezone


class Client(models.Model):
    first_name = models.CharField(max_length=100)
    last_name = models.CharField(max_length=100)
    phone = models.CharField(max_length=30)
    email = models.EmailField(blank=True)

    document_type = models.CharField(max_length=50)
    document_number = models.CharField(max_length=50)

    driving_license_number = models.CharField(max_length=50)
    driving_license_expires_on = models.DateField()

    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_clients",
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                Lower("document_type"),
                Lower("document_number"),
                name="client_doc_type_number_uniq",
            ),
        ]

    def clean(self):
        super().clean()

        for field_name in (
            "first_name",
            "last_name",
            "phone",
            "email",
            "document_type",
            "document_number",
            "driving_license_number",
        ):
            value = getattr(self, field_name)
            if isinstance(value, str):
                setattr(self, field_name, value.strip())

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)

    def has_valid_license(self, on_date: date | None = None) -> bool:
        if on_date is None:
            on_date = timezone.localdate()

        return self.driving_license_expires_on >= on_date

    def __str__(self):
        return f"{self.last_name} {self.first_name}"
