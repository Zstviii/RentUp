from decimal import Decimal

from django import forms

from apps.fleet.models import Tariff, Vehicle
from apps.fleet.presentation import VEHICLE_CLASS_LABELS


class VehicleForm(forms.ModelForm):
    vehicle_class = forms.ChoiceField(
        label="Класс автомобиля",
        choices=[("", "Выберите класс"), *sorted(VEHICLE_CLASS_LABELS.items())],
    )

    class Meta:
        model = Vehicle
        fields = (
            "registration_number",
            "vin",
            "make",
            "model",
            "vehicle_class",
            "tariff",
            "mileage",
            "fuel_level",
            "status",
        )
        labels = {
            "registration_number": "Государственный номер",
            "vin": "VIN",
            "make": "Марка",
            "model": "Модель",
            "tariff": "Тариф",
            "mileage": "Пробег",
            "fuel_level": "Уровень топлива",
            "status": "Состояние",
        }
        widgets = {
            "fuel_level": forms.NumberInput(attrs={"min": "0", "max": "100", "step": "0.01"}),
            "mileage": forms.NumberInput(attrs={"min": "0", "step": "1"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["status"].choices = [
            choice
            for choice in self.fields["status"].choices
            if choice[0] != Vehicle.Status.ARCHIVED
        ]
        self.fields["tariff"].queryset = Tariff.objects.filter(
            is_active=True
        ).order_by("name")


class VehicleSearchForm(forms.Form):
    q = forms.CharField(
        label="Поиск",
        required=False,
        widget=forms.TextInput(attrs={"placeholder": "Номер, VIN, марка или модель"}),
    )
    vehicle_class = forms.ChoiceField(
        label="Класс",
        required=False,
        choices=[("", "Все классы"), *sorted(VEHICLE_CLASS_LABELS.items())],
    )


class VehicleFilterForm(VehicleSearchForm):
    status = forms.ChoiceField(
        label="Состояние",
        required=False,
        choices=[
            ("", "Все состояния"),
            (Vehicle.Status.READY, Vehicle.Status.READY.label),
            (Vehicle.Status.MAINTENANCE, Vehicle.Status.MAINTENANCE.label),
        ],
    )


class VehicleArchiveFilterForm(VehicleSearchForm):
    archived_from = forms.DateField(
        label="Архивировано с",
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    archived_to = forms.DateField(
        label="Архивировано по",
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
    )

    def clean(self):
        cleaned_data = super().clean()
        archived_from = cleaned_data.get("archived_from")
        archived_to = cleaned_data.get("archived_to")
        if archived_from and archived_to and archived_from > archived_to:
            self.add_error(
                "archived_to",
                "Конечная дата не может быть раньше начальной.",
            )
        return cleaned_data


class TariffForm(forms.ModelForm):
    vehicle_class = forms.ChoiceField(
        label="Класс автомобиля",
        choices=[("", "Выберите класс"), *sorted(VEHICLE_CLASS_LABELS.items())],
    )

    class Meta:
        model = Tariff
        fields = (
            "name",
            "vehicle_class",
            "daily_rate",
            "hourly_rate",
            "late_fee_per_hour",
            "fuel_fee_per_percent",
            "is_active",
        )
        labels = {
            "name": "Название",
            "daily_rate": "Тариф за сутки",
            "hourly_rate": "Тариф за час",
            "late_fee_per_hour": "Штраф за час просрочки",
            "fuel_fee_per_percent": "Цена недостачи топлива за %",
            "is_active": "Активен",
        }

