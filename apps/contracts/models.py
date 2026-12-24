from decimal import Decimal

from django.contrib.postgres.constraints import ExclusionConstraint
from django.contrib.postgres.fields import DateTimeRangeField, RangeOperators
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.conf import settings
from django.db import models
from django.db.models import F, Func, Q, Value


class RentalContract(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "Черновик"
        CONFIRMED = "confirmed", "Подтверждён"
        IN_RENT = "in_rent", "В аренде"
        CANCELLED = "cancelled", "Отменён"
        CLOSED = "closed", "Закрыт"

    customer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="contracts",
        verbose_name="клиент",
    )
    vehicle = models.ForeignKey(
        "fleet.Vehicle",
        on_delete=models.PROTECT,
        related_name="contracts",
    )
    tariff = models.ForeignKey(
        "fleet.Tariff",
        on_delete=models.PROTECT,
        related_name="contracts",
    )
    tariff_daily_rate = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
    )
    tariff_hourly_rate = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
    )
    tariff_late_fee_per_hour = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
    )
    tariff_fuel_fee_per_percent = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
    )

    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField()

    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.DRAFT,
    )
    deposit = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    discount_amount = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    estimated_amount = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
    )

    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_rental_contracts",
    )

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(
                    status__in=("draft", "confirmed", "in_rent", "cancelled", "closed")
                ),
                name="contract_status_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(ends_at__gt=models.F("starts_at")),
                name="contract_period_positive",
            ),
            ExclusionConstraint(
                name="contract_vehicle_period_no_overlap",
                expressions=[
                    (F("vehicle"), RangeOperators.EQUAL),
                    (
                        Func(
                            F("starts_at"),
                            F("ends_at"),
                            Value("[)"),
                            function="TSTZRANGE",
                            output_field=DateTimeRangeField(),
                        ),
                        RangeOperators.OVERLAPS,
                    ),
                ],
                condition=Q(status__in=("confirmed", "in_rent")),
            ),
        ]

    def clean(self):
        super().clean()

        if self.starts_at and self.ends_at and self.ends_at <= self.starts_at:
            raise ValidationError(
                {"ends_at": "Окончание договора должно быть позже его начала."}
            )
        if self.status in {self.Status.CONFIRMED, self.Status.IN_RENT} and self.vehicle_id:
            if self.vehicle.status != self.vehicle.Status.READY:
                raise ValidationError(
                    {"vehicle": "Договор можно подтвердить только для готового автомобиля."}
                )

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)

    @property
    def blocks_availability(self) -> bool:
        return self.status in {
            self.Status.CONFIRMED,
            self.Status.IN_RENT,
        }

    def __str__(self):
        customer_name = self.customer.get_full_name() or self.customer.username
        return f"Договор №{self.pk} — {customer_name}"


class AdditionalService(models.Model):
    class BillingType(models.TextChoices):
        PER_CONTRACT = "per_contract", "За договор"
        PER_DAY = "per_day", "За сутки"

    name = models.CharField(max_length=120, unique=True)
    description = models.TextField(blank=True)
    billing_type = models.CharField(max_length=20, choices=BillingType.choices)
    price = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(price__gte=0),
                name="additional_service_price_nonnegative",
            ),
        ]

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class ContractService(models.Model):
    contract = models.ForeignKey(
        RentalContract,
        on_delete=models.PROTECT,
        related_name="service_items",
    )
    service = models.ForeignKey(
        AdditionalService,
        on_delete=models.PROTECT,
        related_name="contract_items",
    )
    service_name = models.CharField(max_length=120)
    quantity = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=Decimal("1.00"),
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    billing_type = models.CharField(
        max_length=20,
        choices=AdditionalService.BillingType.choices,
    )
    unit_price = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    total_amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=("contract", "service"),
                name="contract_service_unique_item",
            ),
            models.CheckConstraint(
                condition=Q(quantity__gt=0),
                name="contract_service_quantity_positive",
            ),
            models.CheckConstraint(
                condition=Q(unit_price__gte=0),
                name="contract_service_price_nonnegative",
            ),
            models.CheckConstraint(
                condition=Q(total_amount__gte=0),
                name="contract_service_total_nonnegative",
            ),
        ]

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.service_name} — договор №{self.contract_id}"


class ContractCharge(models.Model):
    class ChargeType(models.TextChoices):
        SERVICE = "service", "Услуга"
        LATE_FEE = "late_fee", "Просрочка"
        FUEL = "fuel", "Топливо"
        DAMAGE = "damage", "Повреждение"
        OTHER = "other", "Другое"

    contract = models.ForeignKey(
        RentalContract,
        on_delete=models.PROTECT,
        related_name="charges",
    )
    contract_service = models.ForeignKey(
        ContractService,
        on_delete=models.PROTECT,
        related_name="charges",
        null=True,
        blank=True,
    )
    charge_type = models.CharField(max_length=20, choices=ChargeType.choices)
    description = models.TextField()
    quantity = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=Decimal("1.00"),
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    unit_price = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(quantity__gt=0),
                name="contract_charge_quantity_positive",
            ),
            models.CheckConstraint(
                condition=Q(unit_price__gte=0),
                name="contract_charge_price_nonnegative",
            ),
            models.CheckConstraint(
                condition=Q(amount__gte=0),
                name="contract_charge_amount_nonnegative",
            ),
            models.CheckConstraint(
                condition=Q(contract_service__isnull=True) | Q(charge_type="service"),
                name="contract_charge_service_type_check",
            ),
        ]

    def clean(self):
        super().clean()

        if self.contract_service_id and self.contract_id:
            service_contract_id = (
                ContractService.objects.filter(pk=self.contract_service_id)
                .values_list("contract_id", flat=True)
                .first()
            )
            if service_contract_id and service_contract_id != self.contract_id:
                raise ValidationError(
                    {"contract_service": "Услуга относится к другому договору."}
                )

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.get_charge_type_display()} — договор №{self.contract_id}"
