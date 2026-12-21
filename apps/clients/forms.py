import re

from django import forms
from django.db import models


class ClientForm(forms.Form):
    first_name = forms.CharField(max_length=100, label="Имя")
    last_name = forms.CharField(max_length=100, label="Фамилия")
    phone = forms.CharField(
        max_length=30,
        label="Телефон",
        widget=forms.TextInput(attrs={"placeholder": "+7 (999) 123-45-67"}),
    )
    email = forms.EmailField(required=False, label="Электронная почта")
    document_number = forms.CharField(
        max_length=50,
        label="Номер паспорта РФ",
        help_text="10 цифр: серия и номер. Разделители не обязательны.",
    )
    driving_license_number = forms.CharField(
        max_length=50,
        label="Серия и номер В/У",
        help_text="10 цифр: 4 цифры серии и 6 цифр номера. Разделители не обязательны.",
    )
    driving_license_expires_on = forms.DateField(
        label="В/У действует до",
        widget=forms.DateInput(
            format="%Y-%m-%d",
            attrs={"type": "date"},
        ),
    )

    def clean_first_name(self):
        return self._clean_russian_name("first_name", "Имя")

    def clean_last_name(self):
        return self._clean_russian_name("last_name", "Фамилия")

    def _clean_russian_name(self, field_name, label):
        value = " ".join(self.cleaned_data[field_name].split())
        if not re.fullmatch(r"[А-ЯЁа-яё]+(?:[ -][А-ЯЁа-яё]+)*", value):
            raise forms.ValidationError(
                f"{label} можно указывать только русскими буквами; "
                "допускаются пробелы и дефис."
            )
        return value

    def clean_phone(self):
        value = self.cleaned_data["phone"].strip()
        if not re.fullmatch(r"\+7[0-9\s()\-]*", value):
            raise forms.ValidationError(
                "Введите российский номер, начинающийся с +7."
            )

        digits = re.sub(r"[^0-9]", "", value)
        if len(digits) != 11 or not digits.startswith("7"):
            raise forms.ValidationError(
                "Российский номер должен содержать +7 и ещё 10 цифр."
            )
        return f"+{digits}"

    def clean_driving_license_number(self):
        value = self.cleaned_data["driving_license_number"].strip()
        if not re.fullmatch(r"[0-9]{2}\s?[0-9]{2}[\s-]?[0-9]{6}", value):
            raise forms.ValidationError(
                "Введите 4 цифры серии и 6 цифр номера В/У."
            )
        digits = re.sub(r"[^0-9]", "", value)
        return f"{digits[:4]} {digits[4:]}"

    def clean_document_number(self):
        value = self.cleaned_data["document_number"].strip()
        if not re.fullmatch(r"[0-9]{2}\s?[0-9]{2}[\s-]?[0-9]{6}", value):
            raise forms.ValidationError(
                "Введите 4 цифры серии и 6 цифр номера паспорта РФ."
            )
        digits = re.sub(r"[^0-9]", "", value)
        return f"{digits[:4]} {digits[4:]}"

    def clean(self):
        cleaned_data = super().clean()
        cleaned_data["document_type"] = "Паспорт РФ"
        return cleaned_data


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
