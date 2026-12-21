from django.db.models import Q

from apps.contracts.models import RentalContract


def filter_contracts(filters, *, queryset=None):
    contracts = queryset if queryset is not None else RentalContract.objects.select_related(
        "customer",
        "customer__profile",
        "vehicle",
        "tariff",
    )
    query = filters.get("q", "").strip()

    if query:
        search = (
            Q(customer__first_name__icontains=query)
            | Q(customer__last_name__icontains=query)
            | Q(customer__profile__phone__icontains=query)
            | Q(customer__profile__document_number__icontains=query)
            | Q(vehicle__registration_number__icontains=query)
            | Q(vehicle__vin__icontains=query)
            | Q(vehicle__make__icontains=query)
            | Q(vehicle__model__icontains=query)
        )
        if query.isdecimal():
            search |= Q(pk=int(query))
        contracts = contracts.filter(search)

    if filters.get("status"):
        contracts = contracts.filter(status=filters["status"])
    if filters.get("vehicle_class"):
        contracts = contracts.filter(vehicle__vehicle_class=filters["vehicle_class"])
    if filters.get("starts_from"):
        contracts = contracts.filter(
            starts_at__date__gte=filters["starts_from"]
        )
    if filters.get("starts_to"):
        contracts = contracts.filter(starts_at__date__lte=filters["starts_to"])
    if filters.get("amount_min") is not None:
        contracts = contracts.filter(estimated_amount__gte=filters["amount_min"])
    if filters.get("amount_max") is not None:
        contracts = contracts.filter(estimated_amount__lte=filters["amount_max"])

    sort_field = filters.get("sort_by") or "starts_at"
    direction = "-" if filters.get("order") == "desc" else ""
    ordering_fields = {
        "starts_at": "starts_at",
        "estimated_amount": "estimated_amount",
        "created_at": "created_at",
        "customer": "customer__last_name",
        "vehicle": "vehicle__registration_number",
    }
    ordering = ordering_fields[sort_field]

    if sort_field == "customer":
        return contracts.order_by(
            f"{direction}{ordering}",
            f"{direction}customer__first_name",
            "pk",
        )
    return contracts.order_by(f"{direction}{ordering}", "pk")
