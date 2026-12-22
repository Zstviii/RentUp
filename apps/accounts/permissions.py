from functools import wraps

from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Q

from apps.accounts.models import UserProfile
from apps.contracts.models import RentalContract

User = get_user_model()


def role_for(user):
    if not getattr(user, "is_authenticated", False):
        return None
    if getattr(user, "is_superuser", False):
        return UserProfile.Role.ADMINISTRATOR
    profile, _ = UserProfile.objects.get_or_create(user=user)
    return profile.role


def has_role(user, *roles):
    return role_for(user) in roles


def role_required(*roles):
    def decorate(view):
        @login_required
        @wraps(view)
        def checked_view(request, *args, **kwargs):
            if not has_role(request.user, *roles):
                raise PermissionDenied
            return view(request, *args, **kwargs)

        return checked_view

    return decorate


def customers_for_user(user):
    role = role_for(user)
    customers = User.objects.filter(profile__role=UserProfile.Role.CUSTOMER)
    if role in (UserProfile.Role.ADMINISTRATOR, UserProfile.Role.MANAGER):
        return customers
    if role == UserProfile.Role.EMPLOYEE:
        return customers.filter(contracts__created_by=user).distinct()
    if role == UserProfile.Role.CUSTOMER:
        return customers.filter(pk=user.pk)
    return customers.none()


def contracts_for_user(user):
    role = role_for(user)
    contracts = RentalContract.objects.select_related(
        "customer",
        "customer__profile",
        "vehicle",
        "tariff",
    )
    if role in (UserProfile.Role.ADMINISTRATOR, UserProfile.Role.MANAGER):
        return contracts
    if role == UserProfile.Role.EMPLOYEE:
        return contracts.filter(created_by=user)
    if role == UserProfile.Role.CUSTOMER:
        return contracts.filter(customer_id=user.pk)
    return contracts.none()
