from django.contrib.auth import get_user_model
from django.db import transaction

from apps.accounts.models import UserProfile
from apps.audit.models import AuditEntry
from apps.audit.services import record_action

User = get_user_model()


def record_user_activity(*, action, user=None, username="", result=AuditEntry.Result.SUCCESS, message=""):
    label = username or (user.username if user else "Неизвестный логин")
    return record_action(
        action=action,
        object_type="user",
        object_id=user.pk if user else "",
        object_label=f"Пользователь {label}",
        result=result,
        actor=user,
        message=message,
        new_values={"username": label},
    )


def register_customer(*, user):
    profile, _ = UserProfile.objects.get_or_create(user=user)
    profile.role = UserProfile.Role.CUSTOMER
    profile.save(update_fields=("role",))
    return profile


@transaction.atomic
def set_user_role(*, target_user_id, role, actor):
    if role not in UserProfile.Role.values:
        raise ValueError("Выберите допустимую роль.")
    target = User.objects.select_for_update().get(pk=target_user_id)
    profile, _ = UserProfile.objects.select_for_update().get_or_create(user=target)
    if (
        target.is_active
        and profile.role == UserProfile.Role.ADMINISTRATOR
        and role != UserProfile.Role.ADMINISTRATOR
        and _active_administrator_count() <= 1
    ):
        raise ValueError("Нельзя снять роль последнего активного администратора.")
    old_role = profile.role
    profile.role = role
    profile.save(update_fields=("role",))
    record_action(
        action=AuditEntry.Action.USER_ROLE_CHANGED,
        object_type="user",
        object_id=target.pk,
        object_label=f"Пользователь {target.username}",
        actor=actor,
        previous_values={"role": old_role},
        new_values={"role": role},
    )
    return target


@transaction.atomic
def set_user_blocked(*, target_user_id, blocked, actor):
    target = User.objects.select_for_update().get(pk=target_user_id)
    profile, _ = UserProfile.objects.select_for_update().get_or_create(user=target)
    if (
        blocked
        and target.is_active
        and profile.role == UserProfile.Role.ADMINISTRATOR
        and _active_administrator_count() <= 1
    ):
        raise ValueError("Нельзя заблокировать последнего активного администратора.")
    target.is_active = not blocked
    target.save(update_fields=("is_active",))
    action = AuditEntry.Action.USER_BLOCKED if blocked else AuditEntry.Action.USER_UNBLOCKED
    record_action(
        action=action,
        object_type="user",
        object_id=target.pk,
        object_label=f"Пользователь {target.username}",
        actor=actor,
        previous_values={"is_active": not blocked},
        new_values={"is_active": not blocked},
    )
    return target


def _active_administrator_count():
    return UserProfile.objects.filter(
        role=UserProfile.Role.ADMINISTRATOR,
        user__is_active=True,
    ).count()
