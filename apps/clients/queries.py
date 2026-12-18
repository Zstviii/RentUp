from django.db.models import Q
from django.utils import timezone

from apps.clients.forms import ClientFilterForm
from apps.clients.models import Client


def filter_clients(filters, *, queryset=None):
    clients = queryset if queryset is not None else Client.objects.all()
    query = filters.get("q", "").strip()

    if query:
        clients = clients.filter(
            Q(first_name__icontains=query)
            | Q(last_name__icontains=query)
            | Q(phone__icontains=query)
            | Q(email__icontains=query)
            | Q(document_type__icontains=query)
            | Q(document_number__icontains=query)
            | Q(driving_license_number__icontains=query)
        )

    license_status = filters.get("license_status")
    if license_status == ClientFilterForm.LicenseStatus.VALID:
        clients = clients.filter(driving_license_expires_on__gte=timezone.localdate())
    elif license_status == ClientFilterForm.LicenseStatus.EXPIRED:
        clients = clients.filter(driving_license_expires_on__lt=timezone.localdate())

    if filters.get("license_from"):
        clients = clients.filter(
            driving_license_expires_on__gte=filters["license_from"]
        )
    if filters.get("license_to"):
        clients = clients.filter(
            driving_license_expires_on__lte=filters["license_to"]
        )
    if filters.get("created_from"):
        clients = clients.filter(created_at__date__gte=filters["created_from"])
    if filters.get("created_to"):
        clients = clients.filter(created_at__date__lte=filters["created_to"])

    sort_field = filters.get("sort_by") or "last_name"
    direction = "-" if filters.get("order") == "desc" else ""
    if sort_field == "last_name":
        return clients.order_by(
            f"{direction}last_name",
            f"{direction}first_name",
            "pk",
        )
    return clients.order_by(f"{direction}{sort_field}", "pk")
