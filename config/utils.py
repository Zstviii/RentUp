from django.contrib import messages
from django.core.exceptions import ValidationError


def add_service_error(request, error):
    error_messages = (
        error.messages if isinstance(error, ValidationError) else [str(error)]
    )
    for error_message in error_messages:
        messages.error(request, error_message)
