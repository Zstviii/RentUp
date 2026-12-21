import re

from django import forms


class TelephoneInput(forms.TextInput):
    input_type = "tel"


def clean_russian_name(value, label):
    value = " ".join(value.split())
    if not re.fullmatch(r"[А-ЯЁа-яё]+(?:[ -][А-ЯЁа-яё]+)*", value):
        raise forms.ValidationError(
            f"{label} можно указывать только русскими буквами; "
            "допускаются пробелы и дефис."
        )
    return value


def clean_russian_phone(value):
    value = value.strip()
    if not re.fullmatch(r"\+7[0-9\s()\-]*", value):
        raise forms.ValidationError("Введите российский номер, начинающийся с +7.")

    digits = re.sub(r"[^0-9]", "", value)
    if len(digits) != 11 or not digits.startswith("7"):
        raise forms.ValidationError(
            "Российский номер должен содержать +7 и ещё 10 цифр."
        )
    return f"+{digits}"


def clean_russian_series_number(value, document_label):
    value = value.strip()
    if not re.fullmatch(r"[0-9]{2}\s?[0-9]{2}[\s-]?[0-9]{6}", value):
        raise forms.ValidationError(
            f"Введите 4 цифры серии и 6 цифр номера {document_label}."
        )
    digits = re.sub(r"[^0-9]", "", value)
    return f"{digits[:4]} {digits[4:]}"
