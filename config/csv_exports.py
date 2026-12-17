import csv
import io
import logging

from django.db import DatabaseError
from django.http import HttpResponse

logger = logging.getLogger(__name__)


def csv_download(*, filename, headers, rows):
    try:
        output = io.StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(headers)
        writer.writerows(
            tuple(_safe_cell(value) for value in row)
            for row in rows
        )
        response = HttpResponse(
            "\ufeff" + output.getvalue(),
            content_type="text/csv; charset=utf-8",
        )
        response["Content-Disposition"] = f'attachment; filename="{filename}"'
        return response
    except (DatabaseError, OSError, UnicodeError, csv.Error, TypeError, ValueError):
        logger.exception("Не удалось сформировать CSV-файл %s", filename)
        return HttpResponse(
            "Не удалось сформировать файл. Повторите попытку позже.",
            status=500,
            content_type="text/plain; charset=utf-8",
        )


def _safe_cell(value):
    if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r")):
        return f"'{value}"
    return value
