from decimal import Decimal

from django import forms


class RentalIssueForm(forms.Form):
    issued_at = forms.DateTimeField(
        label="Время выдачи",
        required=False,
        input_formats=["%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M"],
        widget=forms.DateTimeInput(
            format="%Y-%m-%dT%H:%M",
            attrs={"type": "datetime-local"},
        ),
    )
    mileage_at_issue = forms.IntegerField(
        label="Пробег при выдаче",
        min_value=0,
    )
    fuel_level_at_issue = forms.DecimalField(
        label="Топливо при выдаче, %",
        min_value=Decimal("0.00"),
        max_value=Decimal("100.00"),
        max_digits=5,
        decimal_places=2,
    )
    condition_notes = forms.CharField(
        label="Состояние и замечания",
        required=False,
        widget=forms.Textarea(attrs={"rows": 3}),
    )


class RentalReturnForm(forms.Form):
    returned_at = forms.DateTimeField(
        label="Время возврата",
        required=False,
        input_formats=["%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M"],
        widget=forms.DateTimeInput(
            format="%Y-%m-%dT%H:%M",
            attrs={"type": "datetime-local"},
        ),
    )
    mileage_at_return = forms.IntegerField(
        label="Пробег при возврате",
        min_value=0,
    )
    fuel_level_at_return = forms.DecimalField(
        label="Топливо при возврате, %",
        min_value=Decimal("0.00"),
        max_value=Decimal("100.00"),
        max_digits=5,
        decimal_places=2,
    )
    damage_charges = forms.DecimalField(
        label="Начисления за повреждения",
        min_value=Decimal("0.00"),
        max_digits=12,
        decimal_places=2,
        initial=Decimal("0.00"),
    )
    needs_maintenance = forms.BooleanField(
        label="Направить автомобиль на обслуживание",
        required=False,
    )
    condition_notes = forms.CharField(
        label="Состояние и замечания",
        required=False,
        widget=forms.Textarea(attrs={"rows": 3}),
    )
