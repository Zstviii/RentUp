from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models


class Tariff(models.Model):
    name = models.CharField(max_length=100)
    vehicle_class = models.CharField(max_length=50)
    daily_rate = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    is_active = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(daily_rate__gt=0),
                name="tariff_daily_rate_positive",
            ),
        ]

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.name} — {self.vehicle_class}"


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

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(models.Q(fuel_level__gte=0) & models.Q(fuel_level__lte=100)),
                name="vehicle_fuel_range",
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
        self.full_clean()
        return super().save(*args, **kwargs)

    def is_ready_for_new_contract(self) -> bool:
        return (
            self.status == self.Status.READY
            and self.tariff.is_active
            and self.vehicle_class == self.tariff.vehicle_class
        )

    def __str__(self):
        return f"{self.make} {self.model} ({self.registration_number})"
