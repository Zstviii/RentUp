from django.contrib.auth import get_user_model
from django.db import transaction

from apps.accounts.models import UserProfile
from apps.audit.models import AuditEntry
from apps.audit.services import record_action

User = get_user_model()


def record_user_activity(
    *,
    action,
    user=None,
    username="",
    result=AuditEntry.Result.SUCCESS,
    message="",
):
    label = username or (user.username if user else "Неизвестный логин")
    return record_action(
        action=action,
        object_type="user",
        object_id=user.pk if user else "",
        object_label=f"Пользователь {label}",
        result=result,
        actor=user,
        message=message,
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
    _lock_active_administrators()
    target = User.objects.select_for_update().get(pk=target_user_id)
    profile, _ = UserProfile.objects.select_for_update().get_or_create(user=target)
    if role == UserProfile.Role.CUSTOMER and profile.role != UserProfile.Role.CUSTOMER:
        raise ValueError("Клиентские аккаунты создаются только через регистрацию.")
    if (
        target.is_active
        and profile.role == UserProfile.Role.ADMINISTRATOR
        and role != UserProfile.Role.ADMINISTRATOR
        and _active_administrator_count() <= 1
    ):
        raise ValueError("Нельзя снять роль последнего активного администратора.")
    old_role = profile.role
    if old_role != role:
        profile.role = role
        profile.save(update_fields=("role",))
    target.is_superuser = role == UserProfile.Role.ADMINISTRATOR
    target.is_staff = role in (
        UserProfile.Role.ADMINISTRATOR,
        UserProfile.Role.MANAGER,
    )
    target.save(update_fields=("is_superuser", "is_staff"))
    if old_role != role:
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
    _lock_active_administrators()
    target = User.objects.select_for_update().get(pk=target_user_id)
    profile, _ = UserProfile.objects.select_for_update().get_or_create(user=target)
    was_active = target.is_active
    if was_active == (not blocked):
        return target
    if (
        blocked
        and target.is_active
        and profile.role == UserProfile.Role.ADMINISTRATOR
        and _active_administrator_count() <= 1
    ):
        raise ValueError("Нельзя заблокировать последнего активного администратора.")
    target.is_active = not blocked
    target.save(update_fields=("is_active",))
    action = (
        AuditEntry.Action.USER_BLOCKED
        if blocked
        else AuditEntry.Action.USER_UNBLOCKED
    )
    record_action(
        action=action,
        object_type="user",
        object_id=target.pk,
        object_label=f"Пользователь {target.username}",
        actor=actor,
        previous_values={"is_active": was_active},
        new_values={"is_active": target.is_active},
    )
    return target


def _active_administrator_count():
    return UserProfile.objects.filter(
        role=UserProfile.Role.ADMINISTRATOR,
        user__is_active=True,
    ).count()


def _lock_active_administrators():
    list(
        User.objects.select_for_update()
        .filter(
            is_active=True,
            profile__role=UserProfile.Role.ADMINISTRATOR,
        )
        .order_by("pk")
        .values_list("pk", flat=True)
    )
