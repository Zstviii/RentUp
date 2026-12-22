from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm
from django.db import models
from django.utils import timezone

from apps.accounts.models import UserProfile
from apps.accounts.validators import (
    TelephoneInput,
    clean_russian_name,
    clean_russian_phone,
    clean_russian_series_number,
)

User = get_user_model()


def _clean_unique_passport_number(value, *, profile=None):
    number = clean_russian_series_number(value, "паспорта РФ")
    profiles = UserProfile.objects.filter(
        document_type__iexact="Паспорт РФ",
        document_number__iexact=number,
    )
    if profile is not None:
        profiles = profiles.exclude(pk=profile.pk)
    if profiles.exists():
        raise forms.ValidationError("Аккаунт с таким номером паспорта уже зарегистрирован.")
    return number


def _clean_driving_license_dates(form, cleaned_data):
    valid_from = cleaned_data.get("driving_license_valid_from")
    expires_on = cleaned_data.get("driving_license_expires_on")
    if valid_from and valid_from > timezone.localdate():
        form.add_error(
            "driving_license_valid_from",
            "Дата выдачи В/У не может быть в будущем.",
        )
    if valid_from and expires_on and expires_on < valid_from:
        form.add_error(
            "driving_license_expires_on",
            "Дата окончания В/У не может быть раньше даты выдачи.",
        )
    return cleaned_data


class CaseInsensitiveAuthenticationForm(AuthenticationForm):
    def clean_username(self):
        username = self.cleaned_data["username"].strip()
        existing_user = User.objects.filter(username__iexact=username).first()
        return existing_user.username if existing_user else username


class RegistrationForm(UserCreationForm):
    email = forms.EmailField(label="Электронная почта")
    first_name = forms.CharField(label="Имя", max_length=100)
    last_name = forms.CharField(label="Фамилия", max_length=100)
    phone = forms.CharField(
        max_length=30,
        label="Телефон",
        initial="+7",
        widget=TelephoneInput(
            attrs={
                "inputmode": "tel",
                "placeholder": "+7 (999) 123-45-67",
            }
        ),
    )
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
    driving_license_valid_from = forms.DateField(
        label="Дата выдачи В/У",
        widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
    )
    driving_license_expires_on = forms.DateField(
        label="Дата окончания В/У",
        widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
    )

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("username", "first_name", "last_name", "email")

    def clean_username(self):
        username = self.cleaned_data["username"].strip()
        if User.objects.filter(username__iexact=username).exists():
            raise forms.ValidationError("Этот логин уже занят.")
        return username

    def clean_first_name(self):
        return clean_russian_name(self.cleaned_data["first_name"], "Имя")

    def clean_last_name(self):
        return clean_russian_name(self.cleaned_data["last_name"], "Фамилия")

    def clean_phone(self):
        return clean_russian_phone(self.cleaned_data["phone"])

    def clean_document_number(self):
        return _clean_unique_passport_number(self.cleaned_data["document_number"])

    def clean_driving_license_number(self):
        return clean_russian_series_number(
            self.cleaned_data["driving_license_number"],
            "В/У",
        )

    def clean(self):
        return _clean_driving_license_dates(self, super().clean())


class CustomerDetailsForm(forms.Form):
    first_name = forms.CharField(max_length=100, label="Имя")
    last_name = forms.CharField(max_length=100, label="Фамилия")
    email = forms.EmailField(label="Электронная почта")
    phone = forms.CharField(
        max_length=30,
        label="Телефон",
        initial="+7",
        widget=TelephoneInput(
            attrs={
                "inputmode": "tel",
                "placeholder": "+7 (999) 123-45-67",
            }
        ),
    )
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
    driving_license_valid_from = forms.DateField(
        label="Дата выдачи В/У",
        widget=forms.DateInput(
            format="%Y-%m-%d",
            attrs={"type": "date"},
        ),
    )
    driving_license_expires_on = forms.DateField(
        label="Дата окончания В/У",
        widget=forms.DateInput(
            format="%Y-%m-%d",
            attrs={"type": "date"},
        ),
    )

    def __init__(self, *args, profile=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.profile = profile

    def clean_first_name(self):
        return clean_russian_name(self.cleaned_data["first_name"], "Имя")

    def clean_last_name(self):
        return clean_russian_name(self.cleaned_data["last_name"], "Фамилия")

    def clean_phone(self):
        return clean_russian_phone(self.cleaned_data["phone"])

    def clean_document_number(self):
        return _clean_unique_passport_number(
            self.cleaned_data["document_number"],
            profile=self.profile,
        )

    def clean_driving_license_number(self):
        return clean_russian_series_number(
            self.cleaned_data["driving_license_number"],
            "В/У",
        )

    def clean(self):
        cleaned_data = super().clean()
        cleaned_data["document_type"] = "Паспорт РФ"
        return _clean_driving_license_dates(self, cleaned_data)

class ProfileForm(forms.ModelForm):
    class Meta:
        model = User
        fields = ("first_name", "last_name", "email")
        labels = {
            "first_name": "Имя",
            "last_name": "Фамилия",
            "email": "Электронная почта",
        }


class VerificationCorrectionForm(forms.Form):
    message = forms.CharField(
        label="Что нужно исправить",
        min_length=5,
        max_length=1000,
        widget=forms.Textarea(attrs={"rows": 3}),
    )


class AdminUserCreationForm(UserCreationForm):
    email = forms.EmailField(label="Электронная почта")
    first_name = forms.CharField(label="Имя", max_length=150)
    last_name = forms.CharField(label="Фамилия", max_length=150)
    role = forms.ChoiceField(
        label="Роль",
        choices=[
            choice
            for choice in UserProfile.Role.choices
            if choice[0] != UserProfile.Role.CUSTOMER
        ],
    )

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("username", "first_name", "last_name", "email")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["role"].initial = UserProfile.Role.EMPLOYEE

    def clean_username(self):
        username = self.cleaned_data["username"].strip()
        if User.objects.filter(username__iexact=username).exists():
            raise forms.ValidationError("Этот логин уже занят.")
        return username

    def save(self, commit=True):
        user = super().save(commit=False)
        user.username = self.cleaned_data["username"].strip()
        if commit:
            role = self.cleaned_data["role"]
            user.is_superuser = role == UserProfile.Role.ADMINISTRATOR
            user.is_staff = role in (
                UserProfile.Role.ADMINISTRATOR,
                UserProfile.Role.MANAGER,
            )
            user.save()
            profile, _ = UserProfile.objects.get_or_create(user=user)
            profile.role = role
            profile.save(update_fields=("role",))
        return user


class UserRoleForm(forms.Form):
    role = forms.ChoiceField(label="Роль", choices=UserProfile.Role.choices)

    def __init__(self, *args, profile, **kwargs):
        super().__init__(*args, **kwargs)
        self.profile = profile
        if profile.role != UserProfile.Role.CUSTOMER:
            self.fields["role"].choices = [
                choice
                for choice in UserProfile.Role.choices
                if choice[0] != UserProfile.Role.CUSTOMER
            ]
        self.initial.setdefault("role", profile.role)


class CustomerFilterForm(forms.Form):
    class LicenseStatus(models.TextChoices):
        VALID = "valid", "Действуют"
        EXPIRED = "expired", "Истекли"

    q = forms.CharField(label="Поиск", required=False)
    license_status = forms.ChoiceField(
        label="Водительское удостоверение",
        required=False,
        choices=[("", "Любой статус"), *LicenseStatus.choices],
    )
    license_issued_on = forms.DateField(
        label="Дата выдачи В/У",
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    license_expires_on = forms.DateField(
        label="Дата окончания В/У",
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    sort_by = forms.ChoiceField(
        label="Сортировать по",
        required=False,
        choices=(
            ("", "Фамилия"),
            ("last_name", "Фамилия"),
            ("created_at", "Дата регистрации"),
            ("driving_license_expires_on", "Дата окончания В/У"),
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
        license_issued_on = cleaned_data.get("license_issued_on")
        license_expires_on = cleaned_data.get("license_expires_on")
        if (
            license_issued_on
            and license_expires_on
            and license_expires_on < license_issued_on
        ):
            self.add_error(
                "license_expires_on",
                "Дата окончания В/У должна быть не раньше даты выдачи.",
            )
        return cleaned_data
