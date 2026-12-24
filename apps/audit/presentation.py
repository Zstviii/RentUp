from decimal import Decimal, InvalidOperation

from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime

from apps.accounts.models import UserProfile
from apps.audit.privacy import is_sensitive_audit_field
from apps.contracts.models import RentalContract
from apps.fleet.models import Vehicle

FIELD_LABELS = {
    "demo": "Демо",
    "first_name": "Имя",
    "last_name": "Фамилия",
    "phone": "Телефон",
    "email": "Электронная почта",
    "document_type": "Тип документа",
    "document_number": "Номер документа",
    "driving_license_number": "Номер водительского удостоверения",
    "driving_license_valid_from": "Дата выдачи В/У",
    "driving_license_expires_on": "Дата окончания В/У",
    "username": "Логин",
    "role": "Роль",
    "is_active": "Статус учётной записи",
    "tariff_is_active": "Активность тарифа",
    "selected": "Выбрано объектов",
    "success": "Успешно обработанные объекты",
    "rejected": "Отклонённые объекты",
    "verification_status": "Проверка учётной записи",
    "customer_id": "Клиент",
    "vehicle_id": "Автомобиль",
    "status": "Статус договора",
    "contract_status": "Статус договора",
    "vehicle_status": "Статус автомобиля",
    "starts_at": "Начало аренды",
    "ends_at": "Окончание аренды",
    "issued_at": "Дата выдачи",
    "returned_at": "Дата возврата",
    "estimated_amount": "Расчётная сумма",
    "final_amount": "Итоговая сумма",
    "deposit": "Залог",
    "discount_amount": "Скидка",
    "vehicle_mileage": "Пробег автомобиля",
    "mileage_at_issue": "Пробег при выдаче",
    "mileage_at_return": "Пробег при возврате",
    "vehicle_fuel_level": "Уровень топлива",
    "fuel_level_at_issue": "Уровень топлива при выдаче",
    "fuel_level_at_return": "Уровень топлива при возврате",
    "late_hours": "Часы просрочки",
    "late_fee_amount": "Плата за просрочку",
    "fuel_fee_amount": "Доплата за топливо",
    "damage_charges": "Плата за повреждения",
    "services_amount": "Стоимость дополнительных услуг",
    "base_rent_amount": "Стоимость аренды",
    "penalties_amount": "Штрафы и доплаты",
}

CHOICE_LABELS = {
    "role": dict(UserProfile.Role.choices),
    "verification_status": dict(UserProfile.VerificationStatus.choices),
    "status": dict(RentalContract.Status.choices),
    "contract_status": dict(RentalContract.Status.choices),
    "vehicle_status": dict(Vehicle.Status.choices),
}

AMOUNT_FIELDS = {
    "estimated_amount",
    "final_amount",
    "deposit",
    "discount_amount",
    "late_fee_amount",
    "fuel_fee_amount",
    "damage_charges",
    "services_amount",
    "base_rent_amount",
    "penalties_amount",
}

DATETIME_FIELDS = {"starts_at", "ends_at", "issued_at", "returned_at"}
PERCENT_FIELDS = {
    "vehicle_fuel_level",
    "fuel_level_at_issue",
    "fuel_level_at_return",
}
MILEAGE_FIELDS = {"vehicle_mileage", "mileage_at_issue", "mileage_at_return"}


def _format_amount(value):
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return f"{value} ₽"

    whole, fraction = f"{amount:.2f}".split(".")
    grouped_whole = f"{int(whole):,}".replace(",", " ")
    return f"{grouped_whole},{fraction} ₽"


def _format_quantity(value):
    try:
        quantity = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return str(value)
    return format(quantity.normalize(), "f")


def _format_value(key, value):
    if is_sensitive_audit_field(key):
        return "Скрыто"

    if value is None:
        if key == "vehicle_id":
            return "Не указан"
        return "Не указано"

    if key in CHOICE_LABELS:
        return CHOICE_LABELS[key].get(value, str(value))

    if key == "is_active" and isinstance(value, bool):
        return "Активна" if value else "Заблокирована"
    if key == "tariff_is_active" and isinstance(value, bool):
        return "Активен" if value else "Неактивен"
    if isinstance(value, bool):
        return "Да" if value else "Нет"

    if key in DATETIME_FIELDS and isinstance(value, str):
        parsed_datetime = parse_datetime(value)
        if parsed_datetime:
            if timezone.is_aware(parsed_datetime):
                parsed_datetime = timezone.localtime(parsed_datetime)
            return parsed_datetime.strftime("%d.%m.%Y %H:%M")

    if key in {
        "driving_license_valid_from",
        "driving_license_expires_on",
    } and isinstance(value, str):
        parsed_date = parse_date(value)
        if parsed_date:
            return parsed_date.strftime("%d.%m.%Y")

    if key in AMOUNT_FIELDS:
        return _format_amount(value)
    if key in MILEAGE_FIELDS:
        try:
            return f"{int(value):,}".replace(",", " ") + " км"
        except (TypeError, ValueError):
            return f"{value} км"
    if key in PERCENT_FIELDS:
        return f"{_format_quantity(value)}%"

    if isinstance(value, dict):
        return "; ".join(
            f"{FIELD_LABELS.get(nested_key, nested_key.replace('_', ' ').capitalize())}: "
            f"{_format_value(nested_key, nested_value)}"
            for nested_key, nested_value in value.items()
        )
    if isinstance(value, (list, tuple)):
        return ", ".join(_format_value(key, item) for item in value)
    return str(value)


def build_change_rows(previous_values, new_values):
    previous_values = previous_values if isinstance(previous_values, dict) else {}
    new_values = new_values if isinstance(new_values, dict) else {}
    keys = dict.fromkeys((*previous_values, *new_values))
    changes = []

    for key in keys:
        has_previous = key in previous_values
        has_new = key in new_values
        if has_previous and has_new and previous_values[key] == new_values[key]:
            continue

        kind = "changed" if has_previous and has_new else "added" if has_new else "removed"
        label = FIELD_LABELS.get(key, key.replace("_", " ").capitalize())
        changes.append(
            {
                "label": label,
                "kind": kind,
                "old_value": (
                    _format_value(key, previous_values[key]) if has_previous else ""
                ),
                "new_value": _format_value(key, new_values[key]) if has_new else "",
            }
        )

    return changes
