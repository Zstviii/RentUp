from datetime import timedelta

from django.conf import settings
from django.db.models import Q
from django.shortcuts import redirect
from django.utils.deprecation import MiddlewareMixin
from django.utils import timezone

from apps.accounts.models import UserProfile


class CustomerVerificationMiddleware(MiddlewareMixin):
    def process_view(self, request, view_func, view_args, view_kwargs):
        user = getattr(request, "user", None)
        if not user or not user.is_authenticated or user.is_superuser:
            return None
        asset_prefixes = (
            settings.STATIC_URL,
            getattr(settings, "MEDIA_URL", ""),
        )
        if any(
            prefix not in {"", "/"}
            and request.path_info.startswith(f"/{prefix.lstrip('/')}")
            for prefix in asset_prefixes
        ):
            return None

        try:
            profile = user.profile
        except UserProfile.DoesNotExist:
            return None

        if (
            profile.role == UserProfile.Role.CUSTOMER
            and (
                profile.verification_status
                != UserProfile.VerificationStatus.APPROVED
                or profile.driving_license_valid_from is None
            )
            and not (
                request.resolver_match.namespace == "accounts"
                and request.resolver_match.url_name in {"verification", "logout"}
            )
        ):
            return redirect("accounts:verification")
        return None


class UserLastActivityMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated:
            now = timezone.now()
            UserProfile.objects.filter(user_id=user.pk).filter(
                Q(last_activity_at__isnull=True)
                | Q(last_activity_at__lt=now - timedelta(minutes=5))
            ).update(last_activity_at=now)
        return response
