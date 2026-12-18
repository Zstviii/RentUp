from django.contrib import messages
from django.contrib.auth import get_user_model, login, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import PasswordChangeForm
from django.contrib.auth.views import LoginView, LogoutView
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.accounts.forms import (
    AdminUserCreationForm,
    CaseInsensitiveAuthenticationForm,
    ProfileForm,
    RegistrationForm,
    UserRoleForm,
)
from apps.accounts.models import UserProfile
from apps.accounts.permissions import role_required
from apps.accounts.services import (
    record_user_activity,
    register_customer,
    set_user_blocked,
    set_user_role,
)
from apps.audit.models import AuditEntry
from apps.audit.services import record_action, record_failure

User = get_user_model()


class RentUpLoginView(LoginView):
    template_name = "accounts/login.html"
    authentication_form = CaseInsensitiveAuthenticationForm
    redirect_authenticated_user = True

    def form_valid(self, form):
        user = form.get_user()
        profile, _ = UserProfile.objects.get_or_create(user=user)
        profile.last_activity_at = timezone.now()
        profile.save(update_fields=("last_activity_at",))
        record_user_activity(action=AuditEntry.Action.LOGIN_SUCCESS, user=user)
        return super().form_valid(form)

    def form_invalid(self, form):
        username = form.data.get("username", "").strip()
        matched_user = User.objects.filter(username__iexact=username).first()
        if matched_user and not matched_user.is_active:
            audit_message = "Попытка входа заблокированной учётной записи."
        else:
            audit_message = "Неуспешная попытка входа."
        messages.error(self.request, "Не удалось войти. Проверьте логин и пароль.")
        record_user_activity(
            action=AuditEntry.Action.LOGIN_FAILURE,
            user=matched_user,
            username=username,
            result=AuditEntry.Result.FAILURE,
            message=audit_message,
        )
        return super().form_invalid(form)


class RentUpLogoutView(LogoutView):
    next_page = reverse_lazy("accounts:login")

    def post(self, request, *args, **kwargs):
        record_user_activity(action=AuditEntry.Action.LOGOUT, user=request.user)
        return super().post(request, *args, **kwargs)


@require_http_methods(["GET", "POST"])
def register(request):
    form = RegistrationForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                user = form.save()
                register_customer(user=user)
                record_action(
                    action=AuditEntry.Action.USER_REGISTERED,
                    object_type="user",
                    object_id=user.pk,
                    object_label=f"Пользователь {user.username}",
                    actor=user,
                    new_values={
                        "username": user.username,
                        "role": UserProfile.Role.CUSTOMER,
                    },
                )
                login(
                    request,
                    user,
                    backend="django.contrib.auth.backends.ModelBackend",
                )
        except IntegrityError:
            form.add_error("username", "Этот логин уже занят.")
        else:
            messages.success(request, "Учётная запись создана.")
            return redirect("accounts:profile")
    return render(request, "accounts/register.html", {"form": form})


@login_required
@require_http_methods(["GET", "POST"])
def profile(request):
    form = ProfileForm(request.POST or None, instance=request.user)
    if request.method == "POST" and form.is_valid():
        old_values = {
            "first_name": request.user.first_name,
            "last_name": request.user.last_name,
            "email": request.user.email,
        }
        user = form.save()
        record_action(
            action=AuditEntry.Action.PROFILE_UPDATED,
            object_type="user",
            object_id=user.pk,
            object_label=f"Пользователь {user.username}",
            actor=user,
            previous_values=old_values,
            new_values={
                "first_name": user.first_name,
                "last_name": user.last_name,
                "email": user.email,
            },
        )
        messages.success(request, "Профиль обновлён.")
        return redirect("accounts:profile")
    return render(request, "accounts/profile.html", {"form": form})


@login_required
@require_http_methods(["GET", "POST"])
def change_password(request):
    form = PasswordChangeForm(request.user, request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        update_session_auth_hash(request, user)
        record_action(
            action=AuditEntry.Action.PASSWORD_CHANGED,
            object_type="user",
            object_id=user.pk,
            object_label=f"Пользователь {user.username}",
            actor=user,
        )
        messages.success(request, "Пароль изменён.")
        return redirect("accounts:password")
    return render(request, "accounts/password.html", {"form": form})


@require_GET
@role_required(UserProfile.Role.ADMINISTRATOR)
def admin_user_list(request):
    users = User.objects.select_related("profile", "profile__client")
    query = request.GET.get("q", "").strip()
    role = request.GET.get("role", "")
    status = request.GET.get("status", "")
    if query:
        users = users.filter(
            Q(username__icontains=query)
            | Q(first_name__icontains=query)
            | Q(last_name__icontains=query)
            | Q(email__icontains=query)
        )
    if role in UserProfile.Role.values:
        users = users.filter(profile__role=role)
    if status == "active":
        users = users.filter(is_active=True)
    elif status == "blocked":
        users = users.filter(is_active=False)

    all_users = User.objects.all()
    role_counts = [
        (role_value, role_label, all_users.filter(profile__role=role_value).count())
        for role_value, role_label in UserProfile.Role.choices
    ]
    role_forms = [
        {
            "profile": user.profile,
            "form": UserRoleForm(profile=user.profile),
        }
        for user in users
    ]
    return render(
        request,
        "accounts/admin/user_list.html",
        {
            "role_forms": role_forms,
            "query": query,
            "selected_role": role,
            "selected_status": status,
            "role_choices": UserProfile.Role.choices,
            "total_count": all_users.count(),
            "active_count": all_users.filter(is_active=True).count(),
            "blocked_count": all_users.filter(is_active=False).count(),
            "role_counts": role_counts,
            "result_count": users.count(),
        },
    )


@require_http_methods(["GET", "POST"])
@role_required(UserProfile.Role.ADMINISTRATOR)
def admin_user_create(request):
    form = AdminUserCreationForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                user = form.save()
                record_action(
                    action=AuditEntry.Action.USER_REGISTERED,
                    object_type="user",
                    object_id=user.pk,
                    object_label=f"Пользователь {user.username}",
                    actor=request.user,
                    new_values={
                        "username": user.username,
                        "role": user.profile.role,
                        "client_id": user.profile.client_id,
                    },
                )
        except IntegrityError:
            form.add_error(
                None,
                "Логин уже занят или клиентская карточка уже привязана к аккаунту.",
            )
        else:
            messages.success(request, f"Пользователь {user.username} создан.")
            return redirect("accounts:admin_users")
    return render(request, "accounts/admin/user_create.html", {"form": form})


@require_POST
@role_required(UserProfile.Role.ADMINISTRATOR)
def admin_user_role(request, user_id):
    target = get_object_or_404(User, pk=user_id)
    profile, _ = UserProfile.objects.get_or_create(user=target)
    form = UserRoleForm(request.POST, profile=profile)
    if not form.is_valid():
        messages.error(request, "Проверьте выбранную роль и привязку клиентской карточки.")
        return redirect("accounts:admin_users")

    previous_client_id = profile.client_id
    try:
        with transaction.atomic():
            target = set_user_role(
                target_user_id=target.pk,
                role=form.cleaned_data["role"],
                actor=request.user,
            )
            profile = UserProfile.objects.select_for_update().get(user=target)
            profile.client = form.cleaned_data["client"]
            profile.save(update_fields=("client",))
            if previous_client_id != profile.client_id:
                record_action(
                    action=AuditEntry.Action.PROFILE_UPDATED,
                    object_type="user",
                    object_id=target.pk,
                    object_label=f"Пользователь {target.username}",
                    actor=request.user,
                    previous_values={"client_id": previous_client_id},
                    new_values={"client_id": profile.client_id},
                )
    except ValueError as error:
        record_failure(
            action=AuditEntry.Action.USER_ROLE_CHANGED,
            object_type="user",
            object_id=target.pk,
            object_label=f"Пользователь {target.username}",
            actor=request.user,
            message=str(error),
        )
        messages.error(request, str(error))
    except IntegrityError:
        messages.error(request, "Клиентская карточка уже привязана к другому аккаунту.")
    else:
        messages.success(request, f"Данные пользователя {target.username} сохранены.")
    return redirect("accounts:admin_users")


@require_POST
@role_required(UserProfile.Role.ADMINISTRATOR)
def admin_user_block(request, user_id):
    return _set_user_block_status(request, user_id, blocked=True)


@require_POST
@role_required(UserProfile.Role.ADMINISTRATOR)
def admin_user_unblock(request, user_id):
    return _set_user_block_status(request, user_id, blocked=False)


def _set_user_block_status(request, user_id, *, blocked):
    target = get_object_or_404(User, pk=user_id)
    try:
        set_user_blocked(
            target_user_id=target.pk,
            blocked=blocked,
            actor=request.user,
        )
    except ValueError as error:
        action = (
            AuditEntry.Action.USER_BLOCKED
            if blocked
            else AuditEntry.Action.USER_UNBLOCKED
        )
        record_failure(
            action=action,
            object_type="user",
            object_id=target.pk,
            object_label=f"Пользователь {target.username}",
            actor=request.user,
            message=str(error),
        )
        messages.error(request, str(error))
    else:
        state = "заблокирован" if blocked else "разблокирован"
        messages.success(request, f"Пользователь {target.username} {state}.")
    return redirect("accounts:admin_users")


@require_GET
@role_required(UserProfile.Role.ADMINISTRATOR)
def admin_user_activity(request, user_id):
    target = get_object_or_404(User, pk=user_id)
    entries = AuditEntry.objects.filter(
        Q(actor=target)
        | Q(object_type="user", object_id=str(target.pk))
    ).select_related("actor")
    return render(
        request,
        "accounts/admin/user_activity.html",
        {
            "target_user": target,
            "entries": entries,
            "result_count": entries.count(),
        },
    )
