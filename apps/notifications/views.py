from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from apps.notifications.models import Notification


@login_required
@require_GET
def notification_list(request):
    notifications = Notification.objects.filter(user=request.user)
    return render(
        request,
        "notifications/list.html",
        {
            "notifications": notifications,
            "unread_count": notifications.filter(is_read=False).count(),
        },
    )


@login_required
@require_POST
def mark_read(request, pk):
    owned = Notification.objects.filter(user=request.user)
    notification = get_object_or_404(owned, pk=pk)
    owned.filter(pk=notification.pk, is_read=False).update(
        is_read=True,
        read_at=timezone.now(),
    )
    return redirect(reverse("notifications:list", fragment=f"event-{pk}"))


@login_required
@require_POST
def mark_all_read(request):
    Notification.objects.filter(user=request.user, is_read=False).update(
        is_read=True,
        read_at=timezone.now(),
    )
    messages.success(request, "Все уведомления отмечены как прочитанные.")
    return redirect("notifications:list")
