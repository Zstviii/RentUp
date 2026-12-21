from apps.notifications.models import Notification


def notify_contract_customer(*, contract, event_type, title, message):
    if not contract.customer.is_active:
        return None
    return Notification.objects.create(
        user=contract.customer,
        contract=contract,
        event_type=event_type,
        title=title,
        message=message,
    )
