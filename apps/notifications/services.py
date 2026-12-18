from apps.accounts.models import UserProfile
from apps.notifications.models import Notification


def notify_contract_customer(*, contract, event_type, title, message):
    profile = (
        UserProfile.objects.select_related("user")
        .filter(
            client_id=contract.client_id,
            role=UserProfile.Role.CUSTOMER,
            user__is_active=True,
        )
        .first()
    )
    if profile is None:
        return None
    return Notification.objects.create(
        user=profile.user,
        contract=contract,
        event_type=event_type,
        title=title,
        message=message,
    )
