from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import render
from django.views.decorators.http import require_GET

from apps.accounts.models import UserProfile
from apps.accounts.permissions import role_required
from apps.audit.forms import AuditFilterForm
from apps.audit.models import AuditEntry
from apps.audit.presentation import build_change_rows


@require_GET
@role_required(UserProfile.Role.ADMINISTRATOR, UserProfile.Role.MANAGER)
def activity_list(request):
    form = AuditFilterForm(request.GET)
    entries = AuditEntry.objects.select_related("actor")

    if form.is_valid():
        filters = form.cleaned_data
        if filters["q"]:
            query = filters["q"].strip()
            entries = entries.filter(
                Q(object_label__icontains=query)
                | Q(object_id__icontains=query)
                | Q(message__icontains=query)
                | Q(actor__username__icontains=query)
                | Q(actor__first_name__icontains=query)
                | Q(actor__last_name__icontains=query)
            )
        if filters["action"]:
            entries = entries.filter(action=filters["action"])
        if filters["object_type"]:
            entries = entries.filter(object_type=filters["object_type"])
        if filters["result"]:
            entries = entries.filter(result=filters["result"])
        if filters["date_from"]:
            entries = entries.filter(created_at__date__gte=filters["date_from"])
        if filters["date_to"]:
            entries = entries.filter(created_at__date__lte=filters["date_to"])

    page_obj = Paginator(entries, 25).get_page(request.GET.get("page"))
    result_count = page_obj.paginator.count
    entries = page_obj.object_list
    for entry in entries:
        previous_values = (
            entry.previous_values if isinstance(entry.previous_values, dict) else {}
        )
        new_values = entry.new_values if isinstance(entry.new_values, dict) else {}
        if entry.action in {
            AuditEntry.Action.LOGIN_SUCCESS,
            AuditEntry.Action.LOGIN_FAILURE,
            AuditEntry.Action.LOGOUT,
        }:
            previous_values = {
                key: value
                for key, value in previous_values.items()
                if key != "username"
            }
            new_values = {
                key: value for key, value in new_values.items() if key != "username"
            }
        entry.change_rows = build_change_rows(
            previous_values,
            new_values,
        )

    pagination_filters = request.GET.copy()
    pagination_filters.pop("page", None)
    return render(
        request,
        "audit/activity_list.html",
        {
            "form": form,
            "entries": entries,
            "result_count": result_count,
            "page_obj": page_obj,
            "pagination_query": pagination_filters.urlencode(),
        },
    )
