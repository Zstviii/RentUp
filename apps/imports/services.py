import csv
import io
import json
import re
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction

from apps.fleet.models import Tariff, Vehicle
from apps.fleet.presentation import VEHICLE_CLASS_LABELS
from apps.imports.models import ImportBatch


REQUIRED_FIELDS = {
    "tariff": (
        "name",
        "vehicle_class",
        "daily_rate",
        "hourly_rate",
    ),
    "vehicle": (
        "registration_number",
        "vin",
        "make",
        "model",
        "vehicle_class",
        "tariff_name",
    ),
}


def parse_import_file(upload):
    filename = (upload.name or "").lower()
    content_type = (upload.content_type or "").lower()
    extension = filename.rsplit(".", 1)[-1] if "." in filename else ""
    if extension not in ("csv", "xlsx", "json"):
        raise ValidationError("Поддерживаются только CSV, XLSX и JSON.")

    upload.seek(0)
    data = upload.read()
    if not data:
        raise ValidationError("Файл пуст.")

    if extension == "csv":
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise ValidationError("CSV-файл должен быть сохранён в UTF-8.") from None
        reader = csv.DictReader(io.StringIO(text))
        if not reader.fieldnames:
            raise ValidationError("CSV-файл не содержит заголовков.")
        rows = list(reader)
        columns = [name.strip() for name in reader.fieldnames if name]
    elif extension == "json":
        try:
            parsed = json.loads(data.decode("utf-8-sig"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise ValidationError("Повреждённый или некорректный JSON-файл.") from None
        if isinstance(parsed, dict):
            for key in ("items", "records", "data"):
                if key in parsed:
                    parsed = parsed[key]
                    break
        if not isinstance(parsed, list) or not parsed:
            raise ValidationError("JSON должен содержать непустой массив записей.")
        if not all(isinstance(row, dict) for row in parsed):
            raise ValidationError("Каждая запись JSON должна быть объектом.")
        rows = parsed
        columns = list(rows[0].keys())
    else:
        if content_type not in ("", "application/vnd.openpyxlformats-officedocument.spreadsheetml.sheet") and "spreadsheet" not in content_type:
            raise ValidationError("Файл не является корректным XLSX-документом.")
        try:
            from openpyxl import load_workbook
            workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        except Exception:
            raise ValidationError("Повреждённый или некорректный XLSX-файл.") from None
        sheet = workbook.active
        values = list(sheet.iter_rows(values_only=True))
        if len(values) < 2:
            raise ValidationError("XLSX-файл пуст или не содержит записей.")
        columns = [str(value).strip() if value is not None else "" for value in values[0]]
        rows = [
            {columns[index]: value for index, value in enumerate(row) if index < len(columns) and columns[index]}
            for row in values[1:]
        ]
        workbook.close()

    if not rows:
        raise ValidationError("Файл не содержит записей.")
    return columns, rows


def _clean_text(row, field, *, required=True):
    value = row.get(field)
    if value is None or str(value).strip() == "":
        if required:
            raise ValidationError(f"Обязательное поле «{field}» не заполнено.")
        return ""
    return str(value).strip()


def _clean_decimal(row, field, *, default=None, minimum=Decimal("0.00")):
    value = row.get(field)
    if value in (None, "") and default is not None:
        return default
    try:
        result = Decimal(str(value).replace(",", ".").strip())
    except (InvalidOperation, AttributeError, TypeError, ValueError):
        raise ValidationError(f"Поле «{field}» должно содержать число.")
    if not result.is_finite() or result < minimum:
        raise ValidationError(f"Поле «{field}» содержит недопустимое число.")
    return result


def _clean_integer(row, field, *, default=None, minimum=0):
    value = row.get(field)
    if value in (None, "") and default is not None:
        return default
    try:
        result = int(str(value).strip())
    except (TypeError, ValueError):
        raise ValidationError(f"Поле «{field}» должно содержать целое число.")
    if result < minimum:
        raise ValidationError(f"Поле «{field}» содержит недопустимое число.")
    return result


def validate_rows(entity, rows):
    missing = [field for field in REQUIRED_FIELDS[entity] if field not in rows[0]]
    if missing:
        return (
            [],
            [
                {
                    "line": index,
                    "field": field,
                    "value": "",
                    "reason": f"Отсутствует обязательное поле «{field}».",
                }
                for index in range(2, len(rows) + 2)
                for field in missing
            ],
            [],
        )

    valid = []
    rejected = []
    duplicates = []
    seen = set()

    for line_number, row in enumerate(rows, start=2):
        errors = []
        try:
            if entity == "tariff":
                name = _clean_text(row, "name")
                vehicle_class = _clean_text(row, "vehicle_class").lower()
                if vehicle_class not in VEHICLE_CLASS_LABELS:
                    raise ValidationError("Недопустимый класс автомобиля.")
                daily_rate = _clean_decimal(row, "daily_rate", minimum=Decimal("0.01"))
                hourly_rate = _clean_decimal(row, "hourly_rate", minimum=Decimal("0.01"))
                late_fee = _clean_decimal(row, "late_fee_per_hour", default=Decimal("0.00"))
                fuel_fee = _clean_decimal(row, "fuel_fee_per_percent", default=Decimal("0.00"))
                active_value = str(row.get("is_active", "true")).strip().lower()
                if active_value not in ("true", "false", "1", "0", "да", "нет", "yes", "no"):
                    raise ValidationError("Поле «is_active» должно быть true или false.")
                is_active = active_value in ("true", "1", "да", "yes")
                cleaned = {
                    "name": name,
                    "vehicle_class": vehicle_class,
                    "daily_rate": str(daily_rate),
                    "hourly_rate": str(hourly_rate),
                    "late_fee_per_hour": str(late_fee),
                    "fuel_fee_per_percent": str(fuel_fee),
                    "is_active": is_active,
                }
                duplicate_key = ("tariff", name.casefold(), vehicle_class)
                exists = Tariff.objects.filter(name__iexact=name, vehicle_class=vehicle_class).exists()
            else:
                registration_number = _clean_text(row, "registration_number")
                vin = _clean_text(row, "vin")
                make = _clean_text(row, "make")
                model = _clean_text(row, "model")
                vehicle_class = _clean_text(row, "vehicle_class").lower()
                tariff_name = _clean_text(row, "tariff_name")
                if vehicle_class not in VEHICLE_CLASS_LABELS:
                    raise ValidationError("Недопустимый класс автомобиля.")
                if len(vin) > 17:
                    raise ValidationError("VIN не может быть длиннее 17 символов.")
                tariff = Tariff.objects.filter(name__iexact=tariff_name, vehicle_class=vehicle_class).first()
                if tariff is None:
                    raise ValidationError("Связанный тариф не найден или имеет другой класс.")
                mileage = _clean_integer(row, "mileage", default=0)
                fuel_level = _clean_decimal(row, "fuel_level", default=Decimal("100.00"))
                if fuel_level < 0 or fuel_level > 100:
                    raise ValidationError("Уровень топлива должен быть от 0 до 100.")
                status_value = str(row.get("status", "ready")).strip().lower()
                status_map = {
                    "ready": Vehicle.Status.READY,
                    "готов к аренде": Vehicle.Status.READY,
                    "maintenance": Vehicle.Status.MAINTENANCE,
                    "на обслуживании": Vehicle.Status.MAINTENANCE,
                    "archived": Vehicle.Status.ARCHIVED,
                    "архивный": Vehicle.Status.ARCHIVED,
                }
                if status_value not in status_map:
                    raise ValidationError("Недопустимый статус автомобиля.")
                cleaned = {
                    "registration_number": registration_number,
                    "vin": vin,
                    "make": make,
                    "model": model,
                    "vehicle_class": vehicle_class,
                    "tariff_name": tariff_name,
                    "mileage": mileage,
                    "fuel_level": str(fuel_level),
                    "status": status_map[status_value],
                }
                duplicate_key = (
                    "vehicle",
                    registration_number.casefold(),
                    vin.casefold(),
                )
                exists = (
                    Vehicle.objects.filter(registration_number__iexact=registration_number).exists()
                    or Vehicle.objects.filter(vin__iexact=vin).exists()
                )
        except ValidationError as error:
            rejected.append({
                "line": line_number,
                "field": "",
                "value": "",
                "reason": "; ".join(error.messages),
            })
            continue

        if duplicate_key in seen:
            duplicates.append({
                "line": line_number,
                "field": "дубликат",
                "value": "",
                "reason": "Дублирующая запись внутри файла.",
            })
            continue
        seen.add(duplicate_key)

        if exists:
            duplicates.append({
                "line": line_number,
                "field": "уникальное поле",
                "value": "",
                "reason": "Запись уже существует в базе данных.",
            })
            continue
        cleaned["_line"] = line_number
        valid.append(cleaned)

    return valid, rejected, duplicates


def _lock_imports():
    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(%s)", [718372640155])


@transaction.atomic
def confirm_import(entity, valid_rows, *, file_hash, actor=None):
    if entity not in ImportBatch.Entity.values:
        raise ValidationError("Неизвестный тип импорта.")
    if not isinstance(file_hash, str) or not re.fullmatch(r"[a-fA-F0-9]{64}", file_hash):
        raise ValidationError("Не удалось подтвердить целостность файла импорта.")

    _lock_imports()
    batch, batch_created = ImportBatch.objects.get_or_create(
        entity=entity,
        file_hash=file_hash.lower(),
        defaults={"actor": actor},
    )
    created = []
    skipped = []
    rejected = []
    if not batch_created:
        return created, [
            {
                "line": row.get("_line", index),
                "reason": "Этот файл уже был обработан.",
            }
            for index, row in enumerate(valid_rows, start=1)
        ], rejected

    for index, row in enumerate(valid_rows, start=1):
        line_number = row.get("_line", index)
        try:
            with transaction.atomic():
                if entity == ImportBatch.Entity.TARIFF:
                    if Tariff.objects.filter(
                        name__iexact=row["name"],
                        vehicle_class=row["vehicle_class"],
                    ).exists():
                        skipped.append({
                            "line": line_number,
                            "reason": "Запись уже существует.",
                        })
                        continue
                    tariff = Tariff.objects.create(
                        name=row["name"],
                        vehicle_class=row["vehicle_class"],
                        daily_rate=Decimal(row["daily_rate"]),
                        hourly_rate=Decimal(row["hourly_rate"]),
                        late_fee_per_hour=Decimal(row["late_fee_per_hour"]),
                        fuel_fee_per_percent=Decimal(row["fuel_fee_per_percent"]),
                        is_active=row["is_active"],
                    )
                    created.append(tariff)
                else:
                    if (
                        Vehicle.objects.filter(
                            registration_number__iexact=row["registration_number"]
                        ).exists()
                        or Vehicle.objects.filter(vin__iexact=row["vin"]).exists()
                    ):
                        skipped.append({
                            "line": line_number,
                            "reason": "Запись уже существует.",
                        })
                        continue
                    tariff = Tariff.objects.filter(
                        name__iexact=row["tariff_name"],
                        vehicle_class=row["vehicle_class"],
                    ).first()
                    if tariff is None:
                        rejected.append({
                            "line": line_number,
                            "reason": "Связанный тариф не найден.",
                        })
                        continue
                    vehicle = Vehicle(
                        registration_number=row["registration_number"],
                        vin=row["vin"],
                        make=row["make"],
                        model=row["model"],
                        vehicle_class=row["vehicle_class"],
                        tariff=tariff,
                        mileage=row["mileage"],
                        fuel_level=Decimal(row["fuel_level"]),
                        status=row["status"],
                    )
                    vehicle.save()
                    created.append(vehicle)
        except (ValidationError, IntegrityError) as error:
            rejected.append({
                "line": line_number,
                "reason": "; ".join(error.messages) if hasattr(error, "messages") else str(error),
            })
    batch.created_count = len(created)
    batch.skipped_count = len(skipped)
    batch.rejected_count = len(rejected)
    batch.save(update_fields=("created_count", "skipped_count", "rejected_count"))
    return created, skipped, rejected
