from django.contrib import messages
from django.core.exceptions import ValidationError
from django.http import HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods, require_GET, require_POST

from apps.accounts.models import UserProfile
from apps.accounts.permissions import (
    clients_for_user,
    contracts_for_user,
    role_required,
)
from apps.audit.models import AuditEntry
from apps.audit.services import record_failure
from apps.clients.forms import ClientFilterForm, ClientForm
from apps.clients.models import Client
from apps.clients.queries import filter_clients
from apps.clients.services import (
    create_client,
    delete_client,
    update_client,
)
from config.csv_exports import csv_download
from config.utils import add_service_error, service_error_messages


@require_GET
@role_required(
    UserProfile.Role.ADMINISTRATOR,
    UserProfile.Role.MANAGER,
    UserProfile.Role.EMPLOYEE,
    UserProfile.Role.CUSTOMER,
)
def client_list(request):
    form = ClientFilterForm(request.GET)
    clients = clients_for_user(request.user)
    if form.is_valid():
        clients = filter_clients(form.cleaned_data, queryset=clients)
    return render(
        request,
        "clients/client_list.html",
        {"clients": clients, "form": form, "result_count": clients.count()},
    )


@require_GET
@role_required(
    UserProfile.Role.ADMINISTRATOR,
    UserProfile.Role.MANAGER,
    UserProfile.Role.EMPLOYEE,
    UserProfile.Role.CUSTOMER,
)
def client_export(request):
    form = ClientFilterForm(request.GET)
    if not form.is_valid():
        return HttpResponseBadRequest(
            "Проверьте параметры фильтрации перед экспортом.",
            content_type="text/plain; charset=utf-8",
        )

    clients = filter_clients(
        form.cleaned_data,
        queryset=clients_for_user(request.user),
    )
    rows = (
        (
            client.pk,
            client.last_name,
            client.first_name,
            client.phone,
            client.email,
            client.document_type,
            client.document_number,
            client.driving_license_number,
            client.driving_license_expires_on,
        )
        for client in clients
    )
    return csv_download(
        filename="clients.csv",
        headers=(
            "ID",
            "Фамилия",
            "Имя",
            "Телефон",
            "Электронная почта",
            "Тип документа",
            "Номер документа",
            "Номер водительского удостоверения",
            "Права действуют до",
        ),
        rows=rows,
    )


@require_http_methods(["GET", "POST"])
@role_required(
    UserProfile.Role.ADMINISTRATOR,
    UserProfile.Role.MANAGER,
    UserProfile.Role.EMPLOYEE,
)
def client_create(request):
    form = ClientForm(request.POST if request.method == "POST" else None)

    if request.method == "POST":
        if form.is_valid():
            try:
                client = create_client(**form.cleaned_data, actor=request.user)
            except (ValidationError, ValueError) as error:
                add_service_error(request, error)
                record_failure(
                    action=AuditEntry.Action.CLIENT_CREATED,
                    object_type="client",
                    object_label="Новая карточка клиента",
                    actor=request.user,
                    message="; ".join(service_error_messages(error)),
                )
            else:
                messages.success(request, "Карточка клиента создана.")
                return redirect("clients:detail", client_id=client.pk)
        else:
            record_failure(
                action=AuditEntry.Action.CLIENT_CREATED,
                object_type="client",
                object_label="Новая карточка клиента",
                actor=request.user,
                message=form.errors.as_text(),
            )

    return render(
        request,
        "clients/client_form.html",
        {"form": form, "heading": "Новый клиент"},
    )


@require_GET
@role_required(
    UserProfile.Role.ADMINISTRATOR,
    UserProfile.Role.MANAGER,
    UserProfile.Role.EMPLOYEE,
    UserProfile.Role.CUSTOMER,
)
def client_detail(request, client_id):
    client = get_object_or_404(clients_for_user(request.user), pk=client_id)
    contracts = (
        contracts_for_user(request.user)
        .filter(client=client)
        .order_by("-created_at")
    )
    return render(
        request,
        "clients/client_detail.html",
        {"client": client, "contracts": contracts},
    )


@require_http_methods(["GET", "POST"])
@role_required(
    UserProfile.Role.ADMINISTRATOR,
    UserProfile.Role.MANAGER,
    UserProfile.Role.EMPLOYEE,
)
def client_update(request, client_id):
    client = get_object_or_404(clients_for_user(request.user), pk=client_id)
    initial = {
        field_name: getattr(client, field_name)
        for field_name in ClientForm.base_fields
    }
    form = ClientForm(
        request.POST if request.method == "POST" else None,
        initial=initial,
    )

    if request.method == "POST" and form.is_valid():
        try:
            update_client(client_id=client.pk, actor=request.user, **form.cleaned_data)
        except Client.DoesNotExist:
            messages.error(request, "Клиент больше не существует.")
            record_failure(
                action=AuditEntry.Action.CLIENT_UPDATED,
                object_type="client",
                object_id=client.pk,
                object_label=f"Клиент с ID {client.pk}",
                actor=request.user,
                message="Клиент больше не существует.",
            )
            return redirect("clients:list")
        except (ValidationError, ValueError) as error:
            add_service_error(request, error)
            record_failure(
                action=AuditEntry.Action.CLIENT_UPDATED,
                object_type="client",
                object_id=client.pk,
                object_label=f"Клиент {client.last_name} {client.first_name}",
                actor=request.user,
                message="; ".join(service_error_messages(error)),
            )
        else:
            messages.success(request, "Карточка клиента обновлена.")
            return redirect("clients:detail", client_id=client.pk)
    elif request.method == "POST":
        record_failure(
            action=AuditEntry.Action.CLIENT_UPDATED,
            object_type="client",
            object_id=client.pk,
            object_label=f"Клиент {client.last_name} {client.first_name}",
            actor=request.user,
            message=form.errors.as_text(),
        )

    return render(
        request,
        "clients/client_form.html",
        {"form": form, "heading": "Редактирование клиента", "client": client},
    )


@require_POST
@role_required(UserProfile.Role.ADMINISTRATOR)
def client_delete(request, client_id):
    client = get_object_or_404(Client, pk=client_id)
    try:
        delete_client(client_id=client.pk, actor=request.user)
    except ValidationError as error:
        add_service_error(request, error)
        return redirect("clients:detail", client_id=client.pk)
    messages.success(request, "Карточка клиента удалена.")
    return redirect("clients:list")
