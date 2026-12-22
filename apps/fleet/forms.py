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
        self.fields["tariff"].queryset = Tariff.objects.filter(
            is_active=True
        ).order_by("name")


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

