import re

from django import forms
from django.core.exceptions import ValidationError


class TelephoneInput(forms.TextInput):
    input_type = "tel"


def clean_russian_name(value, label):
    value = value.strip()
    if not value or not re.fullmatch(r"[А-Яа-яЁё -]+", value):
        raise ValidationError(f"{label}: используйте только русские буквы.")
    return value


def clean_russian_phone(value):
    digits = re.sub(r"\D", "", value)
    if digits.startswith("8"):
        digits = "7" + digits[1:]
    if len(digits) != 11 or not digits.startswith("7"):
        raise ValidationError(
            "Введите российский номер: +7 и ещё 10 цифр."
        )
    return f"+{digits}"


def clean_russian_series_number(value, label):
    digits = re.sub(r"\D", "", value)
    if len(digits) != 10:
        raise ValidationError(f"Введите серию и номер {label}: ровно 10 цифр.")
    return f"{digits[:4]} {digits[4:]}"
