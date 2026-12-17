from decimal import Decimal

from django import forms
from django.db.models import F

from apps.clients.models import Client
from apps.contracts.models import AdditionalService
from apps.fleet.models import Vehicle


class RentalContractForm(forms.Form):
    client = forms.ModelChoiceField(
        queryset=Client.objects.none(),
        label="Клиент",
    )
    vehicle_class = forms.ChoiceField(label="Класс автомобиля", choices=())
    starts_at = forms.DateTimeField(
        label="Начало аренды",
        input_formats=["%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M"],
        widget=forms.DateTimeInput(
            format="%Y-%m-%dT%H:%M",
            attrs={"type": "datetime-local"},
        ),
    )
    ends_at = forms.DateTimeField(
        label="Окончание аренды",
        input_formats=["%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M"],
        widget=forms.DateTimeInput(
            format="%Y-%m-%dT%H:%M",
            attrs={"type": "datetime-local"},
        ),
    )
    deposit = forms.DecimalField(
        label="Залог",
        min_value=Decimal("0.00"),
        max_digits=10,
        decimal_places=2,
        initial=Decimal("0.00"),
    )
    discount_amount = forms.DecimalField(
        label="Скидка",
        min_value=Decimal("0.00"),
        max_digits=10,
        decimal_places=2,
        initial=Decimal("0.00"),
    )
    services = forms.ModelMultipleChoiceField(
        queryset=AdditionalService.objects.none(),
        label="Дополнительные услуги",
        required=False,
        widget=forms.CheckboxSelectMultiple,
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["client"].queryset = Client.objects.order_by(
            "last_name",
            "first_name",
            "pk",
        )
        self.fields["services"].queryset = AdditionalService.objects.filter(
            is_active=True
        ).order_by("name")
        vehicle_classes = (
            Vehicle.objects.filter(
                status=Vehicle.Status.READY,
                tariff__is_active=True,
                tariff__vehicle_class=F("vehicle_class"),
            )
            .order_by("vehicle_class")
            .values_list("vehicle_class", flat=True)
            .distinct()
        )
        self.fields["vehicle_class"].choices = [
            ("", "Выберите класс"),
            *((vehicle_class, vehicle_class) for vehicle_class in vehicle_classes),
        ]

    def clean(self):
        cleaned_data = super().clean()
        starts_at = cleaned_data.get("starts_at")
        ends_at = cleaned_data.get("ends_at")
        if starts_at and ends_at and ends_at <= starts_at:
            self.add_error("ends_at", "Окончание аренды должно быть позже её начала.")
        return cleaned_data
