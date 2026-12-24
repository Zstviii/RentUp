from datetime import timedelta

from django.contrib import messages
from django.http import HttpResponseBadRequest
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_GET

from apps.accounts.models import UserProfile
from apps.accounts.permissions import role_required
from apps.analytics.forms import AnalyticsPeriodForm
from apps.analytics.services import rental_analytics
from config.csv_exports import csv_download


def _period_for_request(request):
    today = timezone.localdate()
    first_day = today.replace(day=1)
    if not request.GET:
        return AnalyticsPeriodForm(
            initial={"date_from": first_day, "date_to": today}
        ), first_day, today

    form = AnalyticsPeriodForm(request.GET)
    if form.is_valid():
        return form, form.cleaned_data["date_from"], form.cleaned_data["date_to"]

    messages.error(request, "Проверьте выбранный период.")
    fallback_start = today - timedelta(days=29)
    return form, fallback_start, today


@require_GET
@role_required(UserProfile.Role.ADMINISTRATOR, UserProfile.Role.MANAGER)
def analytics_dashboard(request):
    form, date_from, date_to = _period_for_request(request)
    analytics = rental_analytics(date_from=date_from, date_to=date_to)
    return render(
        request,
        "analytics/dashboard.html",
        {
            "form": form,
            "date_from": date_from,
            "date_to": date_to,
            "analytics": analytics,
        },
    )


@require_GET
@role_required(UserProfile.Role.ADMINISTRATOR, UserProfile.Role.MANAGER)
def analytics_export(request):
    form = AnalyticsPeriodForm(request.GET)
    if not form.is_valid():
        return HttpResponseBadRequest(
            "Укажите корректный период для экспорта.",
            content_type="text/plain; charset=utf-8",
        )

    date_from = form.cleaned_data["date_from"]
    date_to = form.cleaned_data["date_to"]
    analytics = rental_analytics(date_from=date_from, date_to=date_to)
    rows = [
        ("Показатель", "Значение"),
        ("Период с", date_from),
        ("Период по", date_to),
        ("Договоры, начатые в периоде", analytics["started_contracts"]),
        ("Завершённые аренды", analytics["completed_rentals"]),
        ("Выручка", analytics["revenue"]),
        (
            "Средняя выручка с аренды",
            analytics["average_revenue"]
            if analytics["has_average_revenue"]
            else "Нет данных",
        ),
        (
            "Средняя длительность, часы",
            analytics["average_duration_hours"]
            if analytics["has_average_duration"]
            else "Нет данных",
        ),
        ("Уникальные автомобили в аренде", analytics["unique_vehicles"]),
    ]
    report_rows = [("Сводка", label, value, "") for label, value in rows[1:]]
    report_rows.extend(
        ("Класс автомобиля", row["label"], row["rental_count"], row["revenue"])
        for row in analytics["vehicle_classes"]
    )
    report_rows.extend(
        ("Месяц возврата", row["label"], row["rental_count"], row["revenue"])
        for row in analytics["monthly_revenue"]
    )
    report_rows.extend(
        (
            "Дополнительная услуга",
            row["service_name"],
            row["rental_count"],
            row["revenue"],
        )
        for row in analytics["services"]
    )
    return csv_download(
        filename="rentup-analytics.csv",
        headers=("Раздел", "Показатель или категория", "Количество или значение", "Сумма"),
        rows=report_rows,
    )
