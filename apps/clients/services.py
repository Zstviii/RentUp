from datetime import date

from apps.clients.models import Client


def create_client(
    *,
    first_name,
    last_name,
    phone,
    document_type,
    document_number,
    driving_license_number,
    driving_license_expires_on,
    email="",
):
    required_text = (
        first_name,
        last_name,
        phone,
        document_type,
        document_number,
        driving_license_number,
    )
    if any(not isinstance(value, str) or not value.strip() for value in required_text):
        raise ValueError("Заполните все обязательные текстовые поля клиента.")

    return Client.objects.create(
        first_name=first_name.strip(),
        last_name=last_name.strip(),
        phone=phone.strip(),
        email=(email or "").strip(),
        document_type=document_type.strip(),
        document_number=document_number.strip(),
        driving_license_number=driving_license_number.strip(),
        driving_license_expires_on=driving_license_expires_on,
    )


def find_client_by_document(*, document_type, document_number):
    if not isinstance(document_type, str) or not document_type.strip():
        raise ValueError("Укажите тип документа.")

    if not isinstance(document_number, str) or not document_number.strip():
        raise ValueError("Укажите номер документа.")

    return Client.objects.filter(
        document_type=document_type.strip(),
        document_number=document_number.strip(),
    ).first()


def update_client_contact(*, client_id, phone, email=""):
    if not isinstance(phone, str) or not phone.strip():
        raise ValueError("Телефон не может быть пустым.")

    client = Client.objects.filter(pk=client_id).first()
    if client is None:
        raise Client.DoesNotExist(f"Клиент с id={client_id} не найден.")

    client.phone = phone.strip()
    client.email = (email or "").strip()
    client.save(update_fields=["phone", "email"])
    return client


def is_driving_license_valid(*, client_id, on_date: date | None = None):
    client = Client.objects.filter(pk=client_id).first()
    if client is None:
        raise Client.DoesNotExist(f"Клиент с id={client_id} не найден.")

    return client.has_valid_license(on_date)
