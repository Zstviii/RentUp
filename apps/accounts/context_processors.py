from apps.accounts.permissions import role_for


def user_role(request):
    return {"user_role": role_for(request.user)}
