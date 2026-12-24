from django.shortcuts import render
from django.views.decorators.http import require_GET

from apps.accounts.models import UserProfile
from apps.accounts.permissions import (
    contracts_for_user,
    customers_for_user,
    role_required,
)
from apps.contracts.models import RentalContract
from apps.fleet.models import Vehicle


@require_GET
@role_required(
    UserProfile.Role.ADMINISTRATOR,
    UserProfile.Role.MANAGER,
    UserProfile.Role.EMPLOYEE,
    UserProfile.Role.CUSTOMER,
)
def dashboard(request):
    customers = customers_for_user(request.user)
    contracts = contracts_for_user(request.user)
    context = {
        "client_count": customers.count(),
        "vehicle_count": Vehicle.objects.exclude(status=Vehicle.Status.ARCHIVED).count(),
        "active_contract_count": contracts.filter(
            status__in=(
                RentalContract.Status.CONFIRMED,
                RentalContract.Status.IN_RENT,
            )
        ).count(),
    }
    return render(request, "dashboard.html", context)
