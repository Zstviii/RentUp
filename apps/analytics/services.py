from datetime import datetime, time, timedelta
from decimal import Decimal

from django.db.models import Count, Sum
from django.db.models.functions import TruncMonth
from django.utils import timezone

from apps.fleet.presentation import vehicle_class_label

from apps.contracts.models import ContractService, RentalContract
from apps.returns.models import RentalReturn


def _period_bounds(date_from, date_to):
    start = datetime.combine(date_from, time.min)
    stop = datetime.combine(date_to + timedelta(days=1), time.min)
    current_timezone = timezone.get_current_timezone()
    return (
        timezone.make_aware(start, current_timezone),
        timezone.make_aware(stop, current_timezone),
    )


def _chart_width(value, maximum):
    if maximum <= 0:
        return 0
    return int((Decimal(value) * 100 / Decimal(maximum)).quantize(Decimal("1")))


def rental_analytics(*, date_from, date_to):
    start_at, stop_at = _period_bounds(date_from, date_to)
    started_contracts = RentalContract.objects.filter(
        starts_at__gte=start_at,
        starts_at__lt=stop_at,
    )
    returns = (
        RentalReturn.objects.filter(
            returned_at__gte=start_at,
            returned_at__lt=stop_at,
        )
        .select_related("contract__vehicle", "contract__issue_record")
        .order_by()
    )
    return_count = returns.count()
    revenue = returns.aggregate(total=Sum("final_amount"))["total"] or Decimal("0.00")
    durations_seconds = [
        (rental_return.returned_at - rental_return.contract.issue_record.issued_at).total_seconds()
        for rental_return in returns
        if hasattr(rental_return.contract, "issue_record")
    ]
    average_duration_hours = (
        Decimal(str(sum(durations_seconds) / len(durations_seconds) / 3600)).quantize(
            Decimal("0.01")
        )
        if durations_seconds
        else None
    )
    average_revenue = (
        (revenue / return_count).quantize(Decimal("0.01"))
        if return_count
        else None
    )

    class_rows = list(
        returns.values("contract__vehicle__vehicle_class")
        .annotate(rental_count=Count("pk"), revenue=Sum("final_amount"))
        .order_by("contract__vehicle__vehicle_class")
    )
    max_class_count = max(
        (row["rental_count"] for row in class_rows),
        default=0,
    )
    for row in class_rows:
        row["label"] = vehicle_class_label(
            row.pop("contract__vehicle__vehicle_class")
        )
        row["width_percent"] = _chart_width(row["rental_count"], max_class_count)

    month_rows = list(
        returns.annotate(month=TruncMonth("returned_at"))
        .values("month")
        .annotate(rental_count=Count("pk"), revenue=Sum("final_amount"))
        .order_by("month")
    )
    max_month_revenue = max((row["revenue"] for row in month_rows), default=0)
    for row in month_rows:
        row["label"] = timezone.localtime(row["month"]).strftime("%m.%Y")
        row["width_percent"] = _chart_width(row["revenue"], max_month_revenue)

    service_rows = list(
        ContractService.objects.filter(
            contract__return_record__returned_at__gte=start_at,
            contract__return_record__returned_at__lt=stop_at,
        )
        .values("service_name")
        .annotate(rental_count=Count("contract_id"), revenue=Sum("total_amount"))
        .order_by("-rental_count", "service_name")
    )

    return {
        "started_contracts": started_contracts.count(),
        "completed_rentals": return_count,
        "revenue": revenue,
        "average_revenue": average_revenue,
        "has_average_revenue": average_revenue is not None,
        "average_duration_hours": average_duration_hours,
        "has_average_duration": average_duration_hours is not None,
        "unique_vehicles": returns.values("contract__vehicle_id").distinct().count(),
        "vehicle_classes": class_rows,
        "monthly_revenue": month_rows,
        "services": service_rows,
    }
