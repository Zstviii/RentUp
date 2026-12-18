from datetime import timedelta

from django.db.models import Q
from django.utils import timezone

from apps.accounts.models import UserProfile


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
