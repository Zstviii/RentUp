from django import forms
from django.db import models


class ClientForm(forms.Form):
    first_name = forms.CharField(max_length=100, label="Имя")
    last_name = forms.CharField(max_length=100, label="Фамилия")
    phone = forms.CharField(max_length=30, label="Телефон")
    email = forms.EmailField(required=False, label="Электронная почта")
    document_type = forms.CharField(max_length=50, label="Тип документа")
    document_number = forms.CharField(max_length=50, label="Номер документа")
    driving_license_number = forms.CharField(
        max_length=50,
        label="Номер водительского удостоверения",
    )
    driving_license_expires_on = forms.DateField(
        label="Водительское удостоверение действует до",
        widget=forms.DateInput(
            format="%Y-%m-%d",
            attrs={"type": "date"},
        ),
    )


class ClientFilterForm(forms.Form):
    class LicenseStatus(models.TextChoices):
        VALID = "valid", "Действуют"
        EXPIRED = "expired", "Истекли"

    q = forms.CharField(label="Поиск", required=False)
    license_status = forms.ChoiceField(
        label="Водительские права",
        required=False,
        choices=[("", "Любой статус"), *LicenseStatus.choices],
    )
    license_from = forms.DateField(
        label="Права действуют с",
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    license_to = forms.DateField(
        label="Права действуют по",
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    created_from = forms.DateField(
        label="Клиент добавлен с",
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    created_to = forms.DateField(
        label="Клиент добавлен по",
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    sort_by = forms.ChoiceField(
        label="Сортировать по",
        required=False,
        choices=(
            ("", "Фамилия"),
            ("last_name", "Фамилия"),
            ("created_at", "Дата добавления"),
            ("driving_license_expires_on", "Срок действия прав"),
        ),
        initial="last_name",
    )
    order = forms.ChoiceField(
        label="Порядок",
        required=False,
        choices=(
            ("", "По возрастанию"),
            ("asc", "По возрастанию"),
            ("desc", "По убыванию"),
        ),
        initial="asc",
    )

    def clean(self):
        cleaned_data = super().clean()
        for start_name, end_name in (
            ("license_from", "license_to"),
            ("created_from", "created_to"),
        ):
            start_date = cleaned_data.get(start_name)
            end_date = cleaned_data.get(end_name)
            if start_date and end_date and end_date < start_date:
                self.add_error(end_name, "Конечная дата должна быть не раньше начальной.")
        return cleaned_data
