from django.shortcuts import render

from apps.clients.models import Client
from apps.contracts.models import RentalContract
from apps.fleet.models import Vehicle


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
