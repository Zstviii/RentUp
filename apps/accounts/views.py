from django.contrib import messages
from django.contrib.auth import get_user_model, login, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import PasswordChangeForm
from django.contrib.auth.views import LoginView, LogoutView
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.accounts.forms import (
    AdminUserCreationForm,
    CaseInsensitiveAuthenticationForm,
    CustomerFilterForm,
    CustomerDetailsForm,
    ProfileForm,
    RegistrationForm,
    VerificationCorrectionForm,
    UserRoleForm,
)
from apps.accounts.models import UserProfile
from apps.accounts.permissions import (
    contracts_for_user,
    customers_for_user,
    role_for,
    role_required,
)
from apps.accounts.services import (
    record_user_activity,
    set_user_blocked,
    set_user_role,
)
from apps.audit.models import AuditEntry
from apps.audit.services import record_action, record_failure
from config.csv_exports import csv_download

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
    preserve_staff_session = request.user.is_authenticated and role_for(
        request.user
    ) in (
        UserProfile.Role.ADMINISTRATOR,
        UserProfile.Role.MANAGER,
        UserProfile.Role.EMPLOYEE,
    )
    form = RegistrationForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                user = form.save()
                profile, _ = UserProfile.objects.get_or_create(user=user)
                profile.phone = form.cleaned_data["phone"]
                profile.document_type = "Паспорт РФ"
                profile.document_number = form.cleaned_data["document_number"]
                profile.driving_license_number = form.cleaned_data[
                    "driving_license_number"
                ]
                profile.driving_license_valid_from = form.cleaned_data[
                    "driving_license_valid_from"
                ]
                profile.driving_license_expires_on = form.cleaned_data[
                    "driving_license_expires_on"
                ]
                profile.role = UserProfile.Role.CUSTOMER
                profile.verification_status = (
                    UserProfile.VerificationStatus.PENDING
                )
                profile.verification_message = ""
                profile.save(
                    update_fields=(
                        "phone",
                        "document_type",
                        "document_number",
                        "driving_license_number",
                        "driving_license_valid_from",
                        "driving_license_expires_on",
                        "role",
                        "verification_status",
                        "verification_message",
                    )
                )
                record_action(
                    action=AuditEntry.Action.USER_REGISTERED,
                    object_type="user",
                    object_id=user.pk,
                    object_label=f"Пользователь {user.username}",
                    actor=request.user if preserve_staff_session else user,
                    new_values={
                        "username": user.username,
                        "role": UserProfile.Role.CUSTOMER,
                        "verification_status": (
                            UserProfile.VerificationStatus.PENDING
                        ),
                        "phone": profile.phone,
                        "document_type": profile.document_type,
                        "document_number": profile.document_number,
                        "driving_license_number": profile.driving_license_number,
                        "driving_license_valid_from": (
                            profile.driving_license_valid_from.isoformat()
                        ),
                        "driving_license_expires_on": (
                            profile.driving_license_expires_on.isoformat()
                        ),
                    },
                )
                if not preserve_staff_session:
                    login(
                        request,
                        user,
                        backend="django.contrib.auth.backends.ModelBackend",
                    )
        except ValidationError as error:
            if hasattr(error, "message_dict"):
                for field, errors in error.message_dict.items():
                    form_field = field if field in form.fields else None
                    for message in errors:
                        form.add_error(form_field, message)
            else:
                form.add_error(None, "; ".join(error.messages))
        except IntegrityError:
            form.add_error(
                None,
                "Не удалось создать аккаунт: логин или паспорт уже зарегистрирован.",
            )
        else:
            if preserve_staff_session:
                messages.success(
                    request,
                    "Клиентский аккаунт создан и отправлен на проверку. "
                    "Вы остались в своей учётной записи.",
                )
                return redirect("home")
            messages.success(request, "Аккаунт создан и отправлен на проверку.")
            return redirect("accounts:verification")
    return render(request, "accounts/register.html", {"form": form})


@login_required
@require_http_methods(["GET", "POST"])
def customer_verification(request):
    profile = request.user.profile
    if profile.role != UserProfile.Role.CUSTOMER:
        raise PermissionDenied
    needs_license_start_date = (
        profile.verification_status == UserProfile.VerificationStatus.APPROVED
        and profile.driving_license_valid_from is None
    )
    if (
        profile.verification_status == UserProfile.VerificationStatus.APPROVED
        and not needs_license_start_date
    ):
        return redirect("home")

    form = None
    if (
        profile.verification_status
        == UserProfile.VerificationStatus.CORRECTIONS_REQUESTED
        or needs_license_start_date
    ):
        initial = {
            "first_name": request.user.first_name,
            "last_name": request.user.last_name,
            "email": request.user.email,
            "phone": profile.phone,
            "document_number": profile.document_number,
            "driving_license_number": profile.driving_license_number,
            "driving_license_valid_from": profile.driving_license_valid_from,
            "driving_license_expires_on": profile.driving_license_expires_on,
        }
        form = CustomerDetailsForm(
            request.POST or None,
            initial=initial,
            profile=profile,
        )
        if request.method == "POST" and form.is_valid():
            try:
                with transaction.atomic():
                    previous_values = {
                        "first_name": request.user.first_name,
                        "last_name": request.user.last_name,
                        "email": request.user.email,
                        "phone": profile.phone,
                        "document_type": profile.document_type,
                        "document_number": profile.document_number,
                        "driving_license_number": profile.driving_license_number,
                        "driving_license_valid_from": (
                            profile.driving_license_valid_from.isoformat()
                            if profile.driving_license_valid_from
                            else ""
                        ),
                        "driving_license_expires_on": (
                            profile.driving_license_expires_on.isoformat()
                            if profile.driving_license_expires_on
                            else ""
                        ),
                        "verification_status": profile.verification_status,
                    }
                    request.user.first_name = form.cleaned_data["first_name"]
                    request.user.last_name = form.cleaned_data["last_name"]
                    request.user.email = form.cleaned_data["email"]
                    request.user.save(
                        update_fields=("first_name", "last_name", "email")
                    )
                    profile.phone = form.cleaned_data["phone"]
                    profile.document_type = form.cleaned_data["document_type"]
                    profile.document_number = form.cleaned_data["document_number"]
                    profile.driving_license_number = form.cleaned_data[
                        "driving_license_number"
                    ]
                    profile.driving_license_valid_from = form.cleaned_data[
                        "driving_license_valid_from"
                    ]
                    profile.driving_license_expires_on = form.cleaned_data[
                        "driving_license_expires_on"
                    ]
                    profile.verification_status = (
                        UserProfile.VerificationStatus.PENDING
                    )
                    profile.verification_message = ""
                    profile.save(
                        update_fields=(
                            "phone",
                            "document_type",
                            "document_number",
                            "driving_license_number",
                            "driving_license_valid_from",
                            "driving_license_expires_on",
                            "verification_status",
                            "verification_message",
                        )
                    )
                    record_action(
                        action=AuditEntry.Action.PROFILE_UPDATED,
                        object_type="user",
                        object_id=request.user.pk,
                        object_label=f"Пользователь {request.user.username}",
                        actor=request.user,
                        previous_values=previous_values,
                        new_values={
                            "first_name": request.user.first_name,
                            "last_name": request.user.last_name,
                            "email": request.user.email,
                            "phone": profile.phone,
                            "document_type": profile.document_type,
                            "document_number": profile.document_number,
                            "driving_license_number": (
                                profile.driving_license_number
                            ),
                            "driving_license_valid_from": (
                                profile.driving_license_valid_from.isoformat()
                            ),
                            "driving_license_expires_on": (
                                profile.driving_license_expires_on.isoformat()
                            ),
                            "verification_status": (
                                UserProfile.VerificationStatus.PENDING
                            ),
                        },
                    )
            except IntegrityError:
                form.add_error(
                    "document_number",
                    "Аккаунт с таким номером паспорта уже зарегистрирован.",
                )
            else:
                messages.success(
                    request,
                    "Исправления отправлены. Анкета снова ожидает проверки.",
                )
                return redirect("accounts:verification")

    return render(
        request,
        "accounts/verification.html",
        {
            "profile": profile,
            "form": form,
            "needs_license_start_date": needs_license_start_date,
        },
    )


@require_GET
@role_required(UserProfile.Role.ADMINISTRATOR, UserProfile.Role.MANAGER)
def verification_queue(request):
    profiles = (
        UserProfile.objects.filter(
            role=UserProfile.Role.CUSTOMER,
            verification_status__in=(
                UserProfile.VerificationStatus.PENDING,
                UserProfile.VerificationStatus.CORRECTIONS_REQUESTED,
            ),
        )
        .select_related("user", "verification_reviewed_by")
        .order_by("created_at", "pk")
    )
    return render(
        request,
        "accounts/admin/verification_queue.html",
        {"profiles": profiles, "result_count": profiles.count()},
    )


@require_POST
@role_required(UserProfile.Role.ADMINISTRATOR, UserProfile.Role.MANAGER)
def approve_customer(request, user_id):
    with transaction.atomic():
        profile = get_object_or_404(
            UserProfile.objects.select_for_update().select_related("user"),
            user_id=user_id,
            role=UserProfile.Role.CUSTOMER,
        )
        if profile.verification_status == UserProfile.VerificationStatus.APPROVED:
            messages.info(request, "Аккаунт уже подтверждён.")
            return redirect("accounts:verification_queue")
        if not (
            profile.phone
            and profile.document_number
            and profile.driving_license_number
            and profile.driving_license_valid_from
            and profile.driving_license_expires_on
        ):
            messages.error(
                request,
                "Нельзя подтвердить аккаунт: заполните данные клиента.",
            )
            return redirect("accounts:verification_queue")

        previous_status = profile.verification_status
        profile.verification_status = UserProfile.VerificationStatus.APPROVED
        profile.verification_message = ""
        profile.verification_reviewed_at = timezone.now()
        profile.verification_reviewed_by = request.user
        profile.save(
            update_fields=(
                "verification_status",
                "verification_message",
                "verification_reviewed_at",
                "verification_reviewed_by",
            )
        )
        record_action(
            action=AuditEntry.Action.USER_VERIFIED,
            object_type="user",
            object_id=profile.user_id,
            object_label=f"Пользователь {profile.user.username}",
            actor=request.user,
            previous_values={"verification_status": previous_status},
            new_values={
                "verification_status": UserProfile.VerificationStatus.APPROVED
            },
        )
    messages.success(request, f"Аккаунт {profile.user.username} подтверждён.")
    return redirect("accounts:verification_queue")


@require_POST
@role_required(UserProfile.Role.ADMINISTRATOR, UserProfile.Role.MANAGER)
def request_customer_corrections(request, user_id):
    form = VerificationCorrectionForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Укажите, какие данные клиенту нужно исправить.")
        return redirect("accounts:verification_queue")
    with transaction.atomic():
        profile = get_object_or_404(
            UserProfile.objects.select_for_update().select_related("user"),
            user_id=user_id,
            role=UserProfile.Role.CUSTOMER,
        )
        if profile.verification_status == UserProfile.VerificationStatus.APPROVED:
            messages.error(request, "Подтверждённый аккаунт нельзя вернуть на проверку.")
            return redirect("accounts:verification_queue")
        previous_status = profile.verification_status
        profile.verification_status = (
            UserProfile.VerificationStatus.CORRECTIONS_REQUESTED
        )
        profile.verification_message = form.cleaned_data["message"]
        profile.verification_reviewed_at = timezone.now()
        profile.verification_reviewed_by = request.user
        profile.save(
            update_fields=(
                "verification_status",
                "verification_message",
                "verification_reviewed_at",
                "verification_reviewed_by",
            )
        )
        record_action(
            action=AuditEntry.Action.USER_CORRECTIONS_REQUESTED,
            object_type="user",
            object_id=profile.user_id,
            object_label=f"Пользователь {profile.user.username}",
            actor=request.user,
            previous_values={"verification_status": previous_status},
            new_values={
                "verification_status": (
                    UserProfile.VerificationStatus.CORRECTIONS_REQUESTED
                )
            },
            message=profile.verification_message,
        )
    messages.success(
        request,
        f"Запрос на исправление отправлен клиенту {profile.user.username}.",
    )
    return redirect("accounts:verification_queue")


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
        with transaction.atomic():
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
@role_required(
    UserProfile.Role.ADMINISTRATOR,
    UserProfile.Role.MANAGER,
    UserProfile.Role.EMPLOYEE,
    UserProfile.Role.CUSTOMER,
)
def customer_list(request):
    form = CustomerFilterForm(request.GET)
    is_valid = form.is_valid()
    customers = customer_list_queryset(
        request.user,
        form.cleaned_data if is_valid else {},
    )
    return render(
        request,
        "accounts/customer_list.html",
        {
            "customers": customers,
            "form": form,
            "result_count": customers.count(),
        },
    )


@require_GET
@role_required(
    UserProfile.Role.ADMINISTRATOR,
    UserProfile.Role.MANAGER,
    UserProfile.Role.EMPLOYEE,
    UserProfile.Role.CUSTOMER,
)
def customer_export(request):
    form = CustomerFilterForm(request.GET)
    if not form.is_valid():
        return HttpResponseBadRequest(
            "Проверьте параметры фильтрации перед экспортом.",
            content_type="text/plain; charset=utf-8",
        )
    response = customer_list_queryset(request.user, form.cleaned_data)
    rows = (
        (
            customer.pk,
            customer.username,
            customer.last_name,
            customer.first_name,
            customer.email,
            customer.profile.phone,
            customer.profile.document_number,
            customer.profile.driving_license_number,
            customer.profile.driving_license_valid_from,
            customer.profile.driving_license_expires_on,
        )
        for customer in response
    )
    return csv_download(
        filename="customers.csv",
        headers=(
            "ID аккаунта",
            "Логин",
            "Фамилия",
            "Имя",
            "Электронная почта",
            "Телефон",
            "Паспорт РФ",
            "Серия и номер В/У",
            "Дата выдачи В/У",
            "Дата окончания В/У",
        ),
        rows=rows,
    )


def customer_list_queryset(user, filters):
    customers = (
        customers_for_user(user)
        .filter(profile__verification_status=UserProfile.VerificationStatus.APPROVED)
        .select_related("profile")
    )
    query = filters.get("q", "").strip()
    if query:
        customers = customers.filter(
            Q(username__icontains=query)
            | Q(first_name__icontains=query)
            | Q(last_name__icontains=query)
            | Q(email__icontains=query)
            | Q(profile__phone__icontains=query)
            | Q(profile__document_number__icontains=query)
            | Q(profile__driving_license_number__icontains=query)
        )
    if filters.get("license_status") == CustomerFilterForm.LicenseStatus.VALID:
        customers = customers.filter(
            profile__driving_license_valid_from__lte=timezone.localdate(),
            profile__driving_license_expires_on__gte=timezone.localdate(),
        )
    elif filters.get("license_status") == CustomerFilterForm.LicenseStatus.EXPIRED:
        customers = customers.filter(
            profile__driving_license_expires_on__lt=timezone.localdate()
        )
    if filters.get("license_issued_on"):
        customers = customers.filter(
            profile__driving_license_valid_from=filters["license_issued_on"]
        )
    if filters.get("license_expires_on"):
        customers = customers.filter(
            profile__driving_license_expires_on=filters["license_expires_on"]
        )
    sort_field = filters.get("sort_by") or "last_name"
    direction = "-" if filters.get("order") == "desc" else ""
    order_fields = {
        "last_name": f"{direction}last_name",
        "created_at": f"{direction}profile__created_at",
        "driving_license_expires_on": (
            f"{direction}profile__driving_license_expires_on"
        ),
    }
    return customers.order_by(order_fields[sort_field], "pk")


@require_GET
@role_required(
    UserProfile.Role.ADMINISTRATOR,
    UserProfile.Role.MANAGER,
    UserProfile.Role.EMPLOYEE,
    UserProfile.Role.CUSTOMER,
)
def customer_detail(request, user_id):
    customer = get_object_or_404(
        customers_for_user(request.user).select_related("profile"),
        pk=user_id,
    )
    contracts = contracts_for_user(request.user).filter(customer=customer)
    return render(
        request,
        "accounts/customer_detail.html",
        {"customer": customer, "contracts": contracts},
    )


@require_GET
@role_required(UserProfile.Role.ADMINISTRATOR)
def admin_user_list(request):
    users = User.objects.select_related("profile")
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
                    },
                )
        except IntegrityError:
            form.add_error(
                None,
                "Логин уже занят.",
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
        messages.error(request, "Проверьте выбранную роль.")
        return redirect("accounts:admin_users")

    try:
        target = set_user_role(
            target_user_id=target.pk,
            role=form.cleaned_data["role"],
            actor=request.user,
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
