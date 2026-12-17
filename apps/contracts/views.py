from django.contrib import messages
from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods, require_GET

from apps.clients.models import Client
from apps.contracts.forms import RentalContractForm
from apps.contracts.models import RentalContract
from apps.contracts.services import ServiceSelection, create_rental_contract
from apps.fleet.models import Vehicle
from apps.returns.forms import RentalIssueForm, RentalReturnForm
from apps.returns.models import RentalIssue, RentalReturn
from apps.returns.services import get_contract_history, record_issue, record_return
from config.utils import add_service_error


def _aware_datetime(value):
    if value is not None and timezone.is_naive(value):
        return timezone.make_aware(value)
    return value


@require_GET
def contract_list(request):
    contracts = RentalContract.objects.select_related(
        "client",
        "vehicle",
    ).order_by("-created_at", "-pk")
    status = request.GET.get("status", "")
    valid_statuses = {value for value, _ in RentalContract.Status.choices}
    if status:
        if status in valid_statuses:
            contracts = contracts.filter(status=status)
        else:
            messages.error(request, "Выбран неизвестный статус договора.")
            status = ""

    return render(
        request,
        "contracts/contract_list.html",
        {
            "contracts": contracts,
            "selected_status": status,
            "statuses": RentalContract.Status.choices,
        },
    )


@require_http_methods(["GET", "POST"])
def contract_create(request):
    initial = {}
    if request.method == "GET" and request.GET.get("client_id"):
        initial["client"] = request.GET["client_id"]

    form = RentalContractForm(
        request.POST if request.method == "POST" else None,
        initial=initial,
    )

    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        service_selections = [
            ServiceSelection(service_id=service.pk) for service in data["services"]
        ]
        try:
            contract = create_rental_contract(
                client_id=data["client"].pk,
                vehicle_class=data["vehicle_class"],
                starts_at=_aware_datetime(data["starts_at"]),
                ends_at=_aware_datetime(data["ends_at"]),
                deposit=data["deposit"],
                discount_amount=data["discount_amount"],
                services=service_selections,
            )
        except (
            Client.DoesNotExist,
            ValidationError,
            ValueError,
            Vehicle.DoesNotExist,
        ) as error:
            add_service_error(request, error)
        else:
            messages.success(request, "Договор создан и сохранён.")
            return redirect("contracts:detail", contract_id=contract.pk)

    return render(
        request,
        "contracts/contract_form.html",
        {
            "form": form,
            "has_clients": form.fields["client"].queryset.exists(),
            "has_vehicle_classes": len(form.fields["vehicle_class"].choices) > 1,
        },
    )


@require_http_methods(["GET", "POST"])
def contract_detail(request, contract_id):
    contract = get_object_or_404(
        RentalContract.objects.select_related("client", "vehicle", "tariff"),
        pk=contract_id,
    )
    issue_form = RentalIssueForm()
    return_form = RentalReturnForm()

    if request.method == "POST":
        action = request.POST.get("action")
        if action == "issue":
            issue_form = RentalIssueForm(request.POST)
            if issue_form.is_valid():
                data = issue_form.cleaned_data
                try:
                    record_issue(
                        contract_id=contract.pk,
                        issued_at=_aware_datetime(data["issued_at"]),
                        mileage_at_issue=data["mileage_at_issue"],
                        fuel_level_at_issue=data["fuel_level_at_issue"],
                        condition_notes=data["condition_notes"],
                    )
                except RentalContract.DoesNotExist:
                    messages.error(request, "Договор больше не существует.")
                    return redirect("contracts:list")
                except (
                    Client.DoesNotExist,
                    ValidationError,
                    ValueError,
                    Vehicle.DoesNotExist,
                ) as error:
                    add_service_error(request, error)
                else:
                    messages.success(request, "Выдача автомобиля записана.")
                    return redirect("contracts:detail", contract_id=contract.pk)
        elif action == "return":
            return_form = RentalReturnForm(request.POST)
            if return_form.is_valid():
                data = return_form.cleaned_data
                try:
                    rental_return = record_return(
                        contract_id=contract.pk,
                        returned_at=_aware_datetime(data["returned_at"]),
                        mileage_at_return=data["mileage_at_return"],
                        fuel_level_at_return=data["fuel_level_at_return"],
                        damage_charges=data["damage_charges"],
                        needs_maintenance=data["needs_maintenance"],
                        condition_notes=data["condition_notes"],
                    )
                except RentalContract.DoesNotExist:
                    messages.error(request, "Договор больше не существует.")
                    return redirect("contracts:list")
                except (
                    Client.DoesNotExist,
                    ValidationError,
                    ValueError,
                    Vehicle.DoesNotExist,
                ) as error:
                    add_service_error(request, error)
                else:
                    messages.success(
                        request,
                        "Возврат сохранён. "
                        f"Итоговая сумма — {rental_return.final_amount} ₽.",
                    )
                    return redirect("contracts:detail", contract_id=contract.pk)
        else:
            messages.error(request, "Выберите допустимое действие для договора.")

    issue = RentalIssue.objects.filter(contract=contract).first()
    rental_return = RentalReturn.objects.filter(contract=contract).first()
    history = get_contract_history(contract_id=contract.pk)
    return render(
        request,
        "contracts/contract_detail.html",
        {
            "contract": contract,
            "issue": issue,
            "rental_return": rental_return,
            "history": history,
            "issue_form": issue_form,
            "return_form": return_form,
        },
    )
