from django import forms


class ImportUploadForm(forms.Form):
    ENTITY_CHOICES = (
        ("tariff", "Тарифы"),
        ("vehicle", "Автомобили"),
    )

    entity = forms.ChoiceField(choices=ENTITY_CHOICES, label="Тип данных")
    file = forms.FileField(
        label="Файл импорта",
        widget=forms.FileInput(attrs={"accept": ".csv,.xlsx,.json"}),
    )
