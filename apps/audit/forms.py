from django import forms

from apps.audit.models import AuditEntry


class AuditFilterForm(forms.Form):
    q = forms.CharField(label="Поиск", required=False)
    action = forms.ChoiceField(
        label="Действие",
        required=False,
        choices=[("", "Все действия"), *AuditEntry.Action.choices],
    )
    object_type = forms.ChoiceField(
        label="Тип объекта",
        required=False,
        choices=(
            ("", "Все объекты"),
            ("user", "Учётные записи"),
            ("rental_contract", "Договоры"),
        ),
    )
    result = forms.ChoiceField(
        label="Результат",
        required=False,
        choices=[("", "Любой результат"), *AuditEntry.Result.choices],
    )
    date_from = forms.DateField(
        label="С даты",
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    date_to = forms.DateField(
        label="По дату",
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
    )

    def clean(self):
        cleaned_data = super().clean()
        date_from = cleaned_data.get("date_from")
        date_to = cleaned_data.get("date_to")
        if date_from and date_to and date_to < date_from:
            self.add_error("date_to", "Конечная дата должна быть не раньше начальной.")
        return cleaned_data
