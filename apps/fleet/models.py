from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone

from apps.fleet.presentation import vehicle_class_label


class Tariff(models.Model):
    name = models.CharField(max_length=100)
    vehicle_class = models.CharField(max_length=50)
    daily_rate = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    hourly_rate = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    late_fee_per_hour = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    fuel_fee_per_percent = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    is_active = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(daily_rate__gt=0),
                name="tariff_daily_rate_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(hourly_rate__gt=0),
                name="tariff_hourly_rate_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(late_fee_per_hour__gte=0),
                name="tariff_late_fee_per_hour_nonnegative",
            ),
            models.CheckConstraint(
                condition=models.Q(fuel_fee_per_percent__gte=0),
                name="tariff_fuel_fee_per_percent_nonnegative",
            ),
        ]

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)

    @property
    def class_label(self):
        return vehicle_class_label(self.vehicle_class)

    def __str__(self):
        return f"{self.name} — {self.class_label}"


class Vehicle(models.Model):
    class Status(models.TextChoices):
        READY = "ready", "Готов к аренде"
        MAINTENANCE = "maintenance", "На обслуживании"
        ARCHIVED = "archived", "Архивный"

    registration_number = models.CharField(max_length=20, unique=True)
    vin = models.CharField(max_length=17, unique=True)

    make = models.CharField(max_length=50)
    model = models.CharField(max_length=50)
    vehicle_class = models.CharField(max_length=50)

    tariff = models.ForeignKey(
        Tariff,
        on_delete=models.PROTECT,
        related_name="vehicles",
    )

    mileage = models.PositiveIntegerField(default=0)
    fuel_level = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal("100.00"),
        validators=[
            MinValueValidator(Decimal("0.00")),
            MaxValueValidator(Decimal("100.00")),
        ],
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.READY,
    )
    archived_at = models.DateTimeField(null=True, blank=True)
    archived_at_is_unknown = models.BooleanField(default=False)
    archived_from_status = models.CharField(
        max_length=20,
        choices=(
            (Status.READY, Status.READY.label),
            (Status.MAINTENANCE, Status.MAINTENANCE.label),
        ),
        null=True,
        blank=True,
    )

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(models.Q(fuel_level__gte=0) & models.Q(fuel_level__lte=100)),
                name="vehicle_fuel_range",
            ),
            models.CheckConstraint(
                condition=models.Q(status__in=("ready", "maintenance", "archived")),
                name="vehicle_status_valid",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(
                        status="archived",
                        archived_at__isnull=False,
                        archived_from_status__isnull=False,
                        archived_from_status__in=("ready", "maintenance"),
                    )
                    | models.Q(
                        status__in=("ready", "maintenance"),
                        archived_at__isnull=True,
                        archived_at_is_unknown=False,
                        archived_from_status__isnull=True,
                    )
                ),
                name="vehicle_archive_metadata_consistent",
            ),
        ]

    def clean(self):
        super().clean()

        if self.tariff_id:
            tariff = Tariff.objects.filter(pk=self.tariff_id).first()
            if tariff and tariff.vehicle_class != self.vehicle_class:
                raise ValidationError(
                    {"tariff": "Класс тарифа должен совпадать с классом автомобиля."}
                )

    def save(self, *args, **kwargs):
        if self.status == self.Status.ARCHIVED:
            if self.archived_at is None:
                self.archived_at = timezone.now()
            if self.archived_from_status is None:
                previous_status = None
                if self.pk:
                    previous_status = (
                        type(self).objects.filter(pk=self.pk)
                        .values_list("status", flat=True)
                        .first()
                    )
                self.archived_from_status = (
                    previous_status
                    if previous_status in (self.Status.READY, self.Status.MAINTENANCE)
                    else self.Status.MAINTENANCE
                )
        else:
            self.archived_at = None
            self.archived_at_is_unknown = False
            self.archived_from_status = None

        if kwargs.get("update_fields") is not None:
            kwargs["update_fields"] = set(kwargs["update_fields"]) | {
                "archived_at",
                "archived_at_is_unknown",
                "archived_from_status",
            }
        self.full_clean()
        return super().save(*args, **kwargs)

    @property
    def class_label(self):
        return vehicle_class_label(self.vehicle_class)

    def is_ready_for_new_contract(self) -> bool:
        return (
            self.status == self.Status.READY
            and self.tariff.is_active
            and self.vehicle_class == self.tariff.vehicle_class
        )

    def __str__(self):
        return f"{self.make} {self.model} ({self.registration_number})"
