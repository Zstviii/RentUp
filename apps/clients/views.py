from django.contrib import messages
from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods, require_GET

from apps.clients.forms import ClientForm
from apps.clients.models import Client
from apps.clients.services import (
    create_client,
    list_clients,
    update_client,
)
from config.utils import add_service_error


@require_GET
def client_list(request):
    query = request.GET.get("q", "")
    clients = list_clients(search=query)
    return render(
        request,
        "clients/client_list.html",
        {"clients": clients, "query": query},
    )


@require_http_methods(["GET", "POST"])
def client_create(request):
    form = ClientForm(request.POST if request.method == "POST" else None)

    if request.method == "POST" and form.is_valid():
        try:
            client = create_client(**form.cleaned_data)
        except (ValidationError, ValueError) as error:
            add_service_error(request, error)
        else:
            messages.success(request, "Карточка клиента создана.")
            return redirect("clients:detail", client_id=client.pk)

    return render(
        request,
        "clients/client_form.html",
        {"form": form, "heading": "Новый клиент"},
    )


@require_GET
def client_detail(request, client_id):
    client = get_object_or_404(Client, pk=client_id)
    contracts = client.contracts.select_related("vehicle").order_by("-created_at")
    return render(
        request,
        "clients/client_detail.html",
        {"client": client, "contracts": contracts},
    )


@require_http_methods(["GET", "POST"])
def client_update(request, client_id):
    client = get_object_or_404(Client, pk=client_id)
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
            update_client(client_id=client.pk, **form.cleaned_data)
        except Client.DoesNotExist:
            messages.error(request, "Клиент больше не существует.")
            return redirect("clients:list")
        except (ValidationError, ValueError) as error:
            add_service_error(request, error)
        else:
            messages.success(request, "Карточка клиента обновлена.")
            return redirect("clients:detail", client_id=client.pk)

    return render(
        request,
        "clients/client_form.html",
        {"form": form, "heading": "Редактирование клиента", "client": client},
    )
