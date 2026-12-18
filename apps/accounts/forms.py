from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm
from django.db.models import Q

from apps.accounts.models import UserProfile
from apps.clients.models import Client

User = get_user_model()


class CaseInsensitiveAuthenticationForm(AuthenticationForm):
    def clean_username(self):
        username = self.cleaned_data["username"].strip()
        existing_user = User.objects.filter(username__iexact=username).first()
        return existing_user.username if existing_user else username


class RegistrationForm(UserCreationForm):
    email = forms.EmailField(label="Электронная почта")
    first_name = forms.CharField(label="Имя", max_length=150)
    last_name = forms.CharField(label="Фамилия", max_length=150)

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("username", "first_name", "last_name", "email")

    def clean_username(self):
        username = self.cleaned_data["username"].strip()
        if User.objects.filter(username__iexact=username).exists():
            raise forms.ValidationError("Этот логин уже занят.")
        return username

    def save(self, commit=True):
        user = super().save(commit=False)
        user.username = self.cleaned_data["username"].strip()
        if commit:
            user.save()
            profile, _ = UserProfile.objects.get_or_create(user=user)
            profile.role = UserProfile.Role.CUSTOMER
            profile.save(update_fields=("role",))
        return user


class ProfileForm(forms.ModelForm):
    class Meta:
        model = User
        fields = ("first_name", "last_name", "email")
        labels = {
            "first_name": "Имя",
            "last_name": "Фамилия",
            "email": "Электронная почта",
        }


class AdminUserCreationForm(UserCreationForm):
    email = forms.EmailField(label="Электронная почта")
    first_name = forms.CharField(label="Имя", max_length=150)
    last_name = forms.CharField(label="Фамилия", max_length=150)
    role = forms.ChoiceField(label="Роль", choices=UserProfile.Role.choices)
    client = forms.ModelChoiceField(
        label="Карточка клиента",
        queryset=Client.objects.none(),
        required=False,
    )

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("username", "first_name", "last_name", "email")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["client"].queryset = Client.objects.filter(
            account__isnull=True
        ).order_by("last_name", "first_name", "pk")
        self.fields["role"].initial = UserProfile.Role.EMPLOYEE

    def clean_username(self):
        username = self.cleaned_data["username"].strip()
        if User.objects.filter(username__iexact=username).exists():
            raise forms.ValidationError("Этот логин уже занят.")
        return username

    def clean(self):
        cleaned_data = super().clean()
        if (
            cleaned_data.get("role") != UserProfile.Role.CUSTOMER
            and cleaned_data.get("client")
        ):
            self.add_error(
                "client",
                "Клиентскую карточку можно связать только с ролью «Клиент».",
            )
        return cleaned_data

    def save(self, commit=True):
        user = super().save(commit=False)
        user.username = self.cleaned_data["username"].strip()
        if commit:
            user.save()
            profile, _ = UserProfile.objects.get_or_create(user=user)
            profile.role = self.cleaned_data["role"]
            profile.client = self.cleaned_data.get("client")
            profile.save(update_fields=("role", "client"))
        return user


class UserRoleForm(forms.Form):
    role = forms.ChoiceField(label="Роль", choices=UserProfile.Role.choices)
    client = forms.ModelChoiceField(
        label="Карточка клиента",
        queryset=Client.objects.none(),
        required=False,
    )

    def __init__(self, *args, profile, **kwargs):
        super().__init__(*args, **kwargs)
        self.profile = profile
        self.fields["client"].queryset = Client.objects.filter(
            Q(account__isnull=True) | Q(account=profile)
        ).order_by("last_name", "first_name", "pk")
        self.initial.setdefault("role", profile.role)
        self.initial.setdefault("client", profile.client_id)

    def clean(self):
        cleaned_data = super().clean()
        if (
            cleaned_data.get("role") != UserProfile.Role.CUSTOMER
            and cleaned_data.get("client")
        ):
            self.add_error(
                "client",
                "Клиентскую карточку можно связать только с ролью «Клиент».",
            )
        return cleaned_data
