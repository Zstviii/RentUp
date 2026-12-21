from django.urls import path

from apps.accounts import views

app_name = "accounts"

urlpatterns = [
    path("register/", views.register, name="register"),
    path("login/", views.RentUpLoginView.as_view(), name="login"),
    path("logout/", views.RentUpLogoutView.as_view(), name="logout"),
    path("verification/", views.customer_verification, name="verification"),
    path(
        "manage/verifications/",
        views.verification_queue,
        name="verification_queue",
    ),
    path(
        "manage/verifications/<int:user_id>/approve/",
        views.approve_customer,
        name="approve_customer",
    ),
    path(
        "manage/verifications/<int:user_id>/corrections/",
        views.request_customer_corrections,
        name="request_customer_corrections",
    ),
    path("profile/", views.profile, name="profile"),
    path("password/", views.change_password, name="password"),
    path("customers/", views.customer_list, name="customers"),
    path("customers/export.csv", views.customer_export, name="customer_export"),
    path(
        "customers/<int:user_id>/",
        views.customer_detail,
        name="customer_detail",
    ),
    path("manage/", views.admin_user_list, name="admin_users"),
    path("manage/users/new/", views.admin_user_create, name="admin_user_create"),
    path(
        "manage/users/<int:user_id>/role/",
        views.admin_user_role,
        name="admin_user_role",
    ),
    path(
        "manage/users/<int:user_id>/block/",
        views.admin_user_block,
        name="admin_user_block",
    ),
    path(
        "manage/users/<int:user_id>/unblock/",
        views.admin_user_unblock,
        name="admin_user_unblock",
    ),
    path(
        "manage/users/<int:user_id>/activity/",
        views.admin_user_activity,
        name="admin_user_activity",
    ),
]
