from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_GET

from apps.accounts.models import UserProfile
from apps.accounts.permissions import (
    contracts_for_user,
    customers_for_user,
    role_for,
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
    contracts = contracts_for_user(request.user)
    status = RentalContract.Status
    if role_for(request.user) == UserProfile.Role.CUSTOMER:
        now = timezone.now()
        rentals = list(contracts.filter(status=status.IN_RENT).order_by("ends_at", "pk")[:4])
        if len(rentals) < 4:
            rentals.extend(contracts.filter(
                status=status.CONFIRMED, ends_at__gt=now,
            ).order_by("starts_at", "pk")[:4 - len(rentals)])
        return render(request, "customer_dashboard.html", {
            "current": rentals[0] if rentals else None,
            "other_rentals": rentals[1:],
            "recent_events": request.user.notifications.all()[:3],
            "now": now,
        })

    return render(request, "dashboard.html", {
        "now": timezone.now(),
        "pickups": contracts.filter(status=status.CONFIRMED).order_by("starts_at", "pk")[:4],
        "returns": contracts.filter(status=status.IN_RENT).order_by("ends_at", "pk")[:4],
        "active_contract_count": contracts.filter(
            status__in=(status.CONFIRMED, status.IN_RENT),
        ).count(),
        "client_count": customers_for_user(request.user).filter(
            profile__verification_status=UserProfile.VerificationStatus.APPROVED,
        ).count(),
        "vehicle_count": Vehicle.objects.exclude(status=Vehicle.Status.ARCHIVED).count(),
    })
