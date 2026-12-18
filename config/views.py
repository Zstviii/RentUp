from django.shortcuts import render
from django.views.decorators.http import require_GET

from apps.accounts.models import UserProfile
from apps.accounts.permissions import role_required
from apps.clients.models import Client
from apps.contracts.models import RentalContract
from apps.fleet.models import Vehicle


@require_GET
@role_required(
    UserProfile.Role.ADMINISTRATOR,
    UserProfile.Role.MANAGER,
    UserProfile.Role.EMPLOYEE,
)
def dashboard(request):
    context = {
        "client_count": Client.objects.count(),
        "vehicle_count": Vehicle.objects.count(),
        "active_contract_count": RentalContract.objects.filter(
            status__in=(
                RentalContract.Status.CONFIRMED,
                RentalContract.Status.IN_RENT,
            )
        ).count(),
    }
    return render(request, "dashboard.html", context)
