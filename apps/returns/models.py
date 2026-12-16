from decimal import Decimal

from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models


class RentalIssue(models.Model):
    contract = models.OneToOneField(
        "contracts.RentalContract",
        on_delete=models.PROTECT,
        related_name="issue_record",
    )
    issued_at = models.DateTimeField()
    mileage_at_issue = models.PositiveIntegerField()
    fuel_level_at_issue = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        validators=[
            MinValueValidator(Decimal("0.00")),
            MaxValueValidator(Decimal("100.00")),
        ],
    )
    condition_notes = models.TextField(blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(fuel_level_at_issue__gte=0)
                    & models.Q(fuel_level_at_issue__lte=100)
                ),
                name="issue_fuel_level_range",
            ),
        ]

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)

    def __str__(self):
        return f"Выдача по договору №{self.contract_id}"


class RentalReturn(models.Model):
    contract = models.OneToOneField(
        "contracts.RentalContract",
        on_delete=models.PROTECT,
        related_name="return_record",
    )
    returned_at = models.DateTimeField()
    condition_notes = models.TextField(blank=True)
    late_hours = models.PositiveIntegerField(default=0)
    fuel_shortage_percent = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal("0.00"),
        validators=[
            MinValueValidator(Decimal("0.00")),
            MaxValueValidator(Decimal("100.00")),
        ],
    )
    mileage_at_return = models.PositiveIntegerField()
    fuel_level_at_return = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        validators=[
            MinValueValidator(Decimal("0.00")),
            MaxValueValidator(Decimal("100.00")),
        ],
    )
    needs_maintenance = models.BooleanField(default=False)
    final_amount = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    base_rent_amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    services_amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    late_fee_amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    fuel_fee_amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    damage_charges = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    penalties_amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    discount_amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
    )

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(fuel_level_at_return__gte=0)
                    & models.Q(fuel_level_at_return__lte=100)
                ),
                name="return_fuel_level_range",
            ),
        ]

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)

    def __str__(self):
        return f"Возврат по договору №{self.contract_id}"


class ContractEvent(models.Model):
    class EventType(models.TextChoices):
        ISSUED = "issued", "Автомобиль выдан"
        RETURNED = "returned", "Автомобиль возвращён"
        CLOSED = "closed", "Договор закрыт"

    contract = models.ForeignKey(
        "contracts.RentalContract",
        on_delete=models.PROTECT,
        related_name="events",
    )
    event_type = models.CharField(max_length=20, choices=EventType.choices)
    description = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.get_event_type_display()} — договор №{self.contract_id}"
