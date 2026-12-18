from datetime import date

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.db.models.deletion import ProtectedError

from apps.audit.models import AuditEntry
from apps.audit.services import record_action
from apps.clients.models import Client


def _required_text(value, *, field_name):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Заполните поле «{field_name}».")
    return value.strip()


def _optional_text(value, *, field_name):
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError(f"Поле «{field_name}» должно содержать текст.")
    return value.strip()


def _validate_client_id(client_id):
    if type(client_id) is not int or client_id <= 0:
        raise ValueError("Укажите корректный id клиента.")


def _get_client_or_raise(client_id, *, lock=False):
    _validate_client_id(client_id)
    clients = Client.objects
    if lock:
        clients = clients.select_for_update()

    try:
        return clients.get(pk=client_id)
    except Client.DoesNotExist:
        raise Client.DoesNotExist(f"Клиент с id={client_id} не найден.") from None


def _save_client(client):
    try:
        with transaction.atomic():
            client.save()
    except IntegrityError as error:
        cause = error.__cause__
        constraint_name = getattr(
            getattr(cause, "diag", None), "constraint_name", None
        )
        if (
            constraint_name == "client_doc_type_number_uniq"
            or "client_doc_type_number_uniq" in str(error)
        ):
            raise ValidationError(
                {"document_number": "Клиент с таким документом уже существует."}
            ) from error
        raise


def _client_audit_values(client):
    return {
        "first_name": client.first_name,
        "last_name": client.last_name,
        "phone": client.phone,
        "email": client.email,
        "document_type": client.document_type,
        "document_number": client.document_number,
        "driving_license_number": client.driving_license_number,
        "driving_license_expires_on": client.driving_license_expires_on.isoformat(),
    }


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
    actor=None,
):
    client = Client(
        first_name=_required_text(first_name, field_name="имя"),
        last_name=_required_text(last_name, field_name="фамилия"),
        phone=_required_text(phone, field_name="телефон"),
        email=_optional_text(email, field_name="электронная почта"),
        document_type=_required_text(document_type, field_name="тип документа"),
        document_number=_required_text(document_number, field_name="номер документа"),
        driving_license_number=_required_text(
            driving_license_number,
            field_name="номер водительского удостоверения",
        ),
        driving_license_expires_on=driving_license_expires_on,
        created_by=actor if getattr(actor, "is_authenticated", False) else None,
    )
    with transaction.atomic():
        _save_client(client)
        record_action(
            action=AuditEntry.Action.CLIENT_CREATED,
            object_type="client",
            object_id=client.pk,
            object_label=f"Клиент {client.last_name} {client.first_name}",
            actor=actor,
            new_values=_client_audit_values(client),
        )
    return client


def get_client(*, client_id):
    return _get_client_or_raise(client_id)


def list_clients(*, search=None):
    clients = Client.objects.all()

    if search is not None:
        if not isinstance(search, str):
            raise ValueError("Поисковый запрос должен быть текстом.")

        search = search.strip()
        if search:
            clients = clients.filter(
                Q(first_name__icontains=search)
                | Q(last_name__icontains=search)
                | Q(phone__icontains=search)
                | Q(document_type__icontains=search)
                | Q(document_number__icontains=search)
            )

    return clients.order_by("last_name", "first_name", "pk")


def find_client_by_document(*, document_type, document_number):
    document_type = _required_text(document_type, field_name="тип документа")
    document_number = _required_text(document_number, field_name="номер документа")

    return Client.objects.filter(
        document_type__iexact=document_type,
        document_number__iexact=document_number,
    ).first()


def update_client(
    *,
    client_id,
    first_name,
    last_name,
    phone,
    document_type,
    document_number,
    driving_license_number,
    driving_license_expires_on,
    email="",
    actor=None,
):
    with transaction.atomic():
        client = _get_client_or_raise(client_id, lock=True)
        previous_values = _client_audit_values(client)
        client.first_name = _required_text(first_name, field_name="имя")
        client.last_name = _required_text(last_name, field_name="фамилия")
        client.phone = _required_text(phone, field_name="телефон")
        client.email = _optional_text(email, field_name="электронная почта")
        client.document_type = _required_text(
            document_type,
            field_name="тип документа",
        )
        client.document_number = _required_text(
            document_number,
            field_name="номер документа",
        )
        client.driving_license_number = _required_text(
            driving_license_number,
            field_name="номер водительского удостоверения",
        )
        client.driving_license_expires_on = driving_license_expires_on
        _save_client(client)
        record_action(
            action=AuditEntry.Action.CLIENT_UPDATED,
            object_type="client",
            object_id=client.pk,
            object_label=f"Клиент {client.last_name} {client.first_name}",
            actor=actor,
            previous_values=previous_values,
            new_values=_client_audit_values(client),
        )
    return client


def update_client_contact(*, client_id, phone, email="", actor=None):
    with transaction.atomic():
        client = _get_client_or_raise(client_id, lock=True)
        previous_values = _client_audit_values(client)
        client.phone = _required_text(phone, field_name="телефон")
        client.email = _optional_text(email, field_name="электронная почта")
        _save_client(client)
        record_action(
            action=AuditEntry.Action.CLIENT_UPDATED,
            object_type="client",
            object_id=client.pk,
            object_label=f"Клиент {client.last_name} {client.first_name}",
            actor=actor,
            previous_values=previous_values,
            new_values=_client_audit_values(client),
        )
    return client


def delete_client(*, client_id, actor=None):
    with transaction.atomic():
        client = _get_client_or_raise(client_id, lock=True)
        previous_values = _client_audit_values(client)
        try:
            client.delete()
        except ProtectedError as error:
            raise ValidationError(
                "Нельзя удалить клиента, связанного с договором аренды."
            ) from error
        record_action(
            action=AuditEntry.Action.CLIENT_DELETED,
            object_type="client",
            object_id=client.pk,
            object_label=f"Клиент {client.last_name} {client.first_name}",
            actor=actor,
            previous_values=previous_values,
        )


def is_driving_license_valid(*, client_id, on_date: date | None = None):
    client = _get_client_or_raise(client_id)
    return client.has_valid_license(on_date)
