from django.urls import path

from apps.accounts import views

app_name = "accounts"

urlpatterns = [
    path("register/", views.register, name="register"),
    path("login/", views.RentUpLoginView.as_view(), name="login"),
    path("logout/", views.RentUpLogoutView.as_view(), name="logout"),
    path("profile/", views.profile, name="profile"),
    path("password/", views.change_password, name="password"),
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
