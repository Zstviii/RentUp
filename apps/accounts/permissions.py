from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied

from apps.accounts.models import UserProfile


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
