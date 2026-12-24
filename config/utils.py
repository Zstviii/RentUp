from django.contrib import messages
from django.core.exceptions import ValidationError


def service_error_messages(error):
    if isinstance(error, ValidationError):
        return error.messages
    return [str(error)]


def add_service_error(request, error):
    for error_message in service_error_messages(error):
        messages.error(request, error_message)
