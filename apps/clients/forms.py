from django import forms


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
