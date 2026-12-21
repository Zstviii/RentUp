from decimal import Decimal

from django import forms
from django.contrib.auth import get_user_model
from django.db.models import F

from apps.accounts.models import UserProfile
from apps.contracts.models import AdditionalService, RentalContract
from apps.fleet.models import Vehicle
from apps.fleet.presentation import vehicle_class_label

User = get_user_model()


class CustomerChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, customer):
        name = customer.get_full_name() or customer.username
        phone = customer.profile.phone
        return f"{name} · {phone}" if phone else name


class RentalContractForm(forms.Form):
    customer = CustomerChoiceField(
        queryset=User.objects.none(),
        label="Клиент",
    )
    vehicle_class = forms.ChoiceField(label="Класс автомобиля", choices=())
    starts_at = forms.DateTimeField(
        label="Начало аренды",
        input_formats=["%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M"],
        widget=forms.DateTimeInput(
            format="%Y-%m-%dT%H:%M",
            attrs={"type": "datetime-local"},
        ),
    )
    ends_at = forms.DateTimeField(
        label="Окончание аренды",
        input_formats=["%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M"],
        widget=forms.DateTimeInput(
            format="%Y-%m-%dT%H:%M",
            attrs={"type": "datetime-local"},
        ),
    )
    deposit = forms.DecimalField(
        label="Залог",
        min_value=Decimal("0.00"),
        max_digits=10,
        decimal_places=2,
        initial=Decimal("0.00"),
    )
    discount_amount = forms.DecimalField(
        label="Скидка",
        min_value=Decimal("0.00"),
        max_digits=10,
        decimal_places=2,
        initial=Decimal("0.00"),
    )
    services = forms.ModelMultipleChoiceField(
        queryset=AdditionalService.objects.none(),
        label="Дополнительные услуги",
        required=False,
        widget=forms.CheckboxSelectMultiple,
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["customer"].queryset = (
            User.objects.filter(
                profile__role=UserProfile.Role.CUSTOMER,
                profile__verification_status=UserProfile.VerificationStatus.APPROVED,
                is_active=True,
            )
            .select_related("profile")
            .order_by("last_name", "first_name", "pk")
        )
        self.fields["services"].queryset = AdditionalService.objects.filter(
            is_active=True
        ).order_by("name")
        vehicle_classes = (
            Vehicle.objects.filter(
                status=Vehicle.Status.READY,
                tariff__is_active=True,
                tariff__vehicle_class=F("vehicle_class"),
            )
            .order_by("vehicle_class")
            .values_list("vehicle_class", flat=True)
            .distinct()
        )
        self.fields["vehicle_class"].choices = [
            ("", "Выберите класс"),
            *(
                (vehicle_class, vehicle_class_label(vehicle_class))
                for vehicle_class in vehicle_classes
            ),
        ]

    def clean(self):
        cleaned_data = super().clean()
        starts_at = cleaned_data.get("starts_at")
        ends_at = cleaned_data.get("ends_at")
        if starts_at and ends_at and ends_at <= starts_at:
            self.add_error("ends_at", "Окончание аренды должно быть позже её начала.")
        return cleaned_data


class ContractFilterForm(forms.Form):
    q = forms.CharField(label="Поиск", required=False)
    status = forms.ChoiceField(
        label="Статус",
        required=False,
        choices=[("", "Все статусы"), *RentalContract.Status.choices],
    )
    vehicle_class = forms.ChoiceField(
        label="Класс автомобиля",
        required=False,
        choices=(),
    )
    starts_from = forms.DateField(
        label="Начало аренды с",
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    starts_to = forms.DateField(
        label="Начало аренды по",
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    amount_min = forms.DecimalField(
        label="Сумма от",
        required=False,
        min_value=0,
        decimal_places=2,
        max_digits=12,
    )
    amount_max = forms.DecimalField(
        label="Сумма до",
        required=False,
        min_value=0,
        decimal_places=2,
        max_digits=12,
    )
    sort_by = forms.ChoiceField(
        label="Сортировать по",
        required=False,
        choices=(
            ("", "Начало аренды"),
            ("starts_at", "Начало аренды"),
            ("estimated_amount", "Расчётная сумма"),
            ("created_at", "Дата создания"),
            ("customer", "Фамилия клиента"),
            ("vehicle", "Автомобиль"),
        ),
        initial="starts_at",
    )
    order = forms.ChoiceField(
        label="Порядок",
        required=False,
        choices=(
            ("", "По убыванию"),
            ("asc", "По возрастанию"),
            ("desc", "По убыванию"),
        ),
        initial="desc",
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        classes = (
            Vehicle.objects.order_by("vehicle_class")
            .values_list("vehicle_class", flat=True)
            .distinct()
        )
        self.fields["vehicle_class"].choices = [
            ("", "Все классы"),
            *(
                (vehicle_class, vehicle_class_label(vehicle_class))
                for vehicle_class in classes
            ),
        ]

    def clean(self):
        cleaned_data = super().clean()
        starts_from = cleaned_data.get("starts_from")
        starts_to = cleaned_data.get("starts_to")
        amount_min = cleaned_data.get("amount_min")
        amount_max = cleaned_data.get("amount_max")

        if starts_from and starts_to and starts_to < starts_from:
            self.add_error("starts_to", "Конечная дата должна быть не раньше начальной.")
        if amount_min is not None and amount_max is not None and amount_max < amount_min:
            self.add_error("amount_max", "Верхняя сумма должна быть не меньше нижней.")
        return cleaned_data
