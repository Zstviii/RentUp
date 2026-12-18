from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Q

from apps.accounts.models import UserProfile
from apps.clients.models import Client
from apps.contracts.models import RentalContract


def role_for(user):
    if not getattr(user, "is_authenticated", False):
        return None
    if user.is_superuser:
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


def clients_for_user(user):
    role = role_for(user)
    if role in (UserProfile.Role.ADMINISTRATOR, UserProfile.Role.MANAGER):
        return Client.objects.all()
    if role == UserProfile.Role.EMPLOYEE:
        return Client.objects.filter(
            Q(created_by=user) | Q(contracts__created_by=user)
        ).distinct()
    if role == UserProfile.Role.CUSTOMER:
        profile, _ = UserProfile.objects.get_or_create(user=user)
        if profile.client_id:
            return Client.objects.filter(pk=profile.client_id)
        return Client.objects.none()
    return Client.objects.none()


def contracts_for_user(user):
    role = role_for(user)
    contracts = RentalContract.objects.select_related("client", "vehicle", "tariff")
    if role in (UserProfile.Role.ADMINISTRATOR, UserProfile.Role.MANAGER):
        return contracts
    if role == UserProfile.Role.EMPLOYEE:
        return contracts.filter(created_by=user)
    if role == UserProfile.Role.CUSTOMER:
        profile, _ = UserProfile.objects.get_or_create(user=user)
        if profile.client_id:
            return contracts.filter(client_id=profile.client_id)
        return contracts.none()
    return contracts.none()
