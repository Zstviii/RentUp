from django.contrib import messages
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import HttpResponseBadRequest, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods, require_GET

from apps.accounts.models import UserProfile
from apps.accounts.permissions import (
    customers_for_user,
    contracts_for_user,
    has_role,
    role_required,
)
from apps.audit.models import AuditEntry
from apps.audit.services import record_failure
from apps.contracts.forms import (
    ContractFilterForm,
    RentalContractForm,
    VehicleAvailabilityForm,
)
from apps.contracts.models import RentalContract
from apps.contracts.queries import filter_contracts
from apps.contracts.services import (
    ServiceSelection,
    available_vehicles_for_period,
    create_rental_contract,
    ready_vehicles_for_class,
)
from apps.fleet.models import Vehicle
from apps.fleet.presentation import vehicle_class_label
from apps.returns.forms import RentalIssueForm, RentalReturnForm
from apps.returns.models import RentalIssue, RentalReturn
from apps.returns.services import get_contract_history, record_issue, record_return
from config.csv_exports import csv_download
from config.utils import add_service_error, service_error_messages

User = get_user_model()


def _aware_datetime(value):
    if value is not None and timezone.is_naive(value):
        return timezone.make_aware(value)
    return value


@require_GET
@role_required(
    UserProfile.Role.ADMINISTRATOR,
    UserProfile.Role.MANAGER,
    UserProfile.Role.EMPLOYEE,
    UserProfile.Role.CUSTOMER,
)
def contract_list(request):
    form = ContractFilterForm(request.GET)
    is_valid = form.is_valid()
    contracts = contracts_for_user(request.user)
    if is_valid:
        contracts = filter_contracts(form.cleaned_data, queryset=contracts)

    advanced_filter_names = (
        "starts_from",
        "starts_to",
        "amount_min",
        "amount_max",
        "sort_by",
        "order",
    )
    advanced_filters_active = any(
        form[name].errors
        or form[name].value()
        not in (None, "", form[name].field.initial)
        for name in advanced_filter_names
    )

    return render(
        request,
        "contracts/contract_list.html",
        {
            "contracts": contracts,
            "form": form,
            "advanced_filters_active": advanced_filters_active,
            "result_count": contracts.count(),
        },
    )


@require_GET
@role_required(
    UserProfile.Role.ADMINISTRATOR,
    UserProfile.Role.MANAGER,
    UserProfile.Role.EMPLOYEE,
    UserProfile.Role.CUSTOMER,
)
def contract_export(request):
    form = ContractFilterForm(request.GET)
    if not form.is_valid():
        return HttpResponseBadRequest(
            "Проверьте параметры фильтрации перед экспортом.",
            content_type="text/plain; charset=utf-8",
        )

    contracts = filter_contracts(
        form.cleaned_data,
        queryset=contracts_for_user(request.user),
    )
    rows = (
        (
            contract.pk,
            contract.customer.last_name,
            contract.customer.first_name,
            contract.customer.profile.phone,
            contract.vehicle.registration_number,
            contract.vehicle.make,
            contract.vehicle.model,
            vehicle_class_label(contract.vehicle.vehicle_class),
            contract.starts_at,
            contract.ends_at,
            contract.get_status_display(),
            contract.estimated_amount,
            contract.deposit,
        )
        for contract in contracts
    )
    return csv_download(
        filename="contracts.csv",
        headers=(
            "ID договора",
            "Фамилия клиента",
            "Имя клиента",
            "Телефон",
            "Регистрационный номер",
            "Марка",
            "Модель",
            "Класс автомобиля",
            "Начало аренды",
            "Окончание аренды",
            "Статус",
            "Расчётная сумма",
            "Залог",
        ),
        rows=rows,
    )


@require_http_methods(["GET", "POST"])
@role_required(
    UserProfile.Role.ADMINISTRATOR,
    UserProfile.Role.MANAGER,
    UserProfile.Role.EMPLOYEE,
)
def contract_create(request):
    initial = {}
    if request.method == "GET" and request.GET.get("customer_id"):
        initial["customer"] = request.GET["customer_id"]

    form = RentalContractForm(
        request.POST if request.method == "POST" else None,
        initial=initial,
    )
    form.fields["customer"].queryset = (
        customers_for_user(request.user)
        .filter(
            profile__verification_status=UserProfile.VerificationStatus.APPROVED,
            is_active=True,
        )
        .select_related("profile")
    )

    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        service_selections = [
            ServiceSelection(service_id=service.pk) for service in data["services"]
        ]
        try:
            contract = create_rental_contract(
                customer_id=data["customer"].pk,
                vehicle_id=data["vehicle"].pk,
                starts_at=_aware_datetime(data["starts_at"]),
                ends_at=_aware_datetime(data["ends_at"]),
                deposit=data["deposit"],
                discount_amount=data["discount_amount"],
                services=service_selections,
                actor=request.user,
            )
        except (
            User.DoesNotExist,
            ValidationError,
            ValueError,
            Vehicle.DoesNotExist,
        ) as error:
            add_service_error(request, error)
            record_failure(
                action=AuditEntry.Action.CONTRACT_CREATED,
                object_type="rental_contract",
                object_label="Новый договор аренды",
                actor=request.user,
                message="; ".join(service_error_messages(error)),
            )
        else:
            messages.success(request, "Договор создан и сохранён.")
            return redirect("contracts:detail", contract_id=contract.pk)
    elif request.method == "POST":
        record_failure(
            action=AuditEntry.Action.CONTRACT_CREATED,
            object_type="rental_contract",
            object_label="Новый договор аренды",
            actor=request.user,
            message=form.errors.as_text(),
        )

    return render(
        request,
        "contracts/contract_form.html",
        {
            "form": form,
            "has_customers": form.fields["customer"].queryset.exists(),
            "has_vehicles": bool(form.fields["vehicle_class"].choices[1:]),
        },
    )


@require_GET
@role_required(
    UserProfile.Role.ADMINISTRATOR,
    UserProfile.Role.MANAGER,
    UserProfile.Role.EMPLOYEE,
)
def vehicle_availability(request):
    form = VehicleAvailabilityForm(request.GET)
    if not form.is_valid():
        return JsonResponse(
            {"error": "Проверьте даты начала и окончания аренды."},
            status=400,
        )

    vehicle_class = form.cleaned_data["vehicle_class"]
    starts_at = form.cleaned_data["starts_at"]
    ends_at = form.cleaned_data["ends_at"]
    if starts_at and ends_at:
        vehicles = available_vehicles_for_period(
            starts_at=_aware_datetime(starts_at),
            ends_at=_aware_datetime(ends_at),
            vehicle_class=vehicle_class,
        )
    else:
        vehicles = ready_vehicles_for_class(vehicle_class=vehicle_class)
    return JsonResponse(
        {
            "vehicles": [
                {
                    "id": vehicle.pk,
                    "label": (
                        f"{vehicle} — {vehicle_class_label(vehicle.vehicle_class)}"
                    ),
                }
                for vehicle in vehicles
            ]
        }
    )


@require_http_methods(["GET", "POST"])
@role_required(
    UserProfile.Role.ADMINISTRATOR,
    UserProfile.Role.MANAGER,
    UserProfile.Role.EMPLOYEE,
    UserProfile.Role.CUSTOMER,
)
def contract_detail(request, contract_id):
    contract = get_object_or_404(contracts_for_user(request.user), pk=contract_id)
    issue_form = RentalIssueForm()
    return_form = RentalReturnForm()

    if request.method == "POST":
        if not has_role(
            request.user,
            UserProfile.Role.ADMINISTRATOR,
            UserProfile.Role.MANAGER,
            UserProfile.Role.EMPLOYEE,
        ):
            raise PermissionDenied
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
                        actor=request.user,
                    )
                except RentalContract.DoesNotExist:
                    messages.error(request, "Договор больше не существует.")
                    record_failure(
                        action=AuditEntry.Action.VEHICLE_ISSUED,
                        object_type="rental_contract",
                        object_id=contract.pk,
                        object_label=f"Договор №{contract.pk}",
                        actor=request.user,
                        message="Договор больше не существует.",
                    )
                    return redirect("contracts:list")
                except (
                    User.DoesNotExist,
                    ValidationError,
                    ValueError,
                    Vehicle.DoesNotExist,
                ) as error:
                    add_service_error(request, error)
                    record_failure(
                        action=AuditEntry.Action.VEHICLE_ISSUED,
                        object_type="rental_contract",
                        object_id=contract.pk,
                        object_label=f"Договор №{contract.pk}",
                        actor=request.user,
                        message="; ".join(service_error_messages(error)),
                    )
                else:
                    messages.success(request, "Выдача автомобиля записана.")
                    return redirect("contracts:detail", contract_id=contract.pk)
            else:
                record_failure(
                    action=AuditEntry.Action.VEHICLE_ISSUED,
                    object_type="rental_contract",
                    object_id=contract.pk,
                    object_label=f"Договор №{contract.pk}",
                    actor=request.user,
                    message=issue_form.errors.as_text(),
                )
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
                        actor=request.user,
                    )
                except RentalContract.DoesNotExist:
                    messages.error(request, "Договор больше не существует.")
                    record_failure(
                        action=AuditEntry.Action.VEHICLE_RETURNED,
                        object_type="rental_contract",
                        object_id=contract.pk,
                        object_label=f"Договор №{contract.pk}",
                        actor=request.user,
                        message="Договор больше не существует.",
                    )
                    return redirect("contracts:list")
                except (
                    User.DoesNotExist,
                    ValidationError,
                    ValueError,
                    Vehicle.DoesNotExist,
                ) as error:
                    add_service_error(request, error)
                    record_failure(
                        action=AuditEntry.Action.VEHICLE_RETURNED,
                        object_type="rental_contract",
                        object_id=contract.pk,
                        object_label=f"Договор №{contract.pk}",
                        actor=request.user,
                        message="; ".join(service_error_messages(error)),
                    )
                else:
                    messages.success(
                        request,
                        "Возврат сохранён. "
                        f"Итоговая сумма — {rental_return.final_amount} ₽.",
                    )
                    return redirect("contracts:detail", contract_id=contract.pk)
            else:
                record_failure(
                    action=AuditEntry.Action.VEHICLE_RETURNED,
                    object_type="rental_contract",
                    object_id=contract.pk,
                    object_label=f"Договор №{contract.pk}",
                    actor=request.user,
                    message=return_form.errors.as_text(),
                )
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
