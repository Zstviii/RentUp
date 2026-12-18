from django.contrib import messages
from django.contrib.auth import get_user_model, login, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import PasswordChangeForm
from django.contrib.auth.views import LoginView, LogoutView
from django.db import transaction
from django.shortcuts import redirect, render
from django.urls import reverse_lazy
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from apps.accounts.forms import (
    CaseInsensitiveAuthenticationForm,
    ProfileForm,
    RegistrationForm,
)
from apps.accounts.models import UserProfile
from apps.accounts.services import record_user_activity, register_customer
from apps.audit.models import AuditEntry
from apps.audit.services import record_action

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
            message = "Попытка входа заблокированной учётной записи."
        else:
            message = "Неуспешная попытка входа."
        record_user_activity(
            action=AuditEntry.Action.LOGIN_FAILURE,
            user=matched_user,
            username=username,
            result=AuditEntry.Result.FAILURE,
            message=message,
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
        with transaction.atomic():
            user = form.save()
            register_customer(user=user)
            record_action(
                action=AuditEntry.Action.USER_REGISTERED,
                object_type="user",
                object_id=user.pk,
                object_label=f"Пользователь {user.username}",
                actor=user,
                new_values={"username": user.username, "role": UserProfile.Role.CUSTOMER},
            )
            login(request, user, backend="django.contrib.auth.backends.ModelBackend")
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
