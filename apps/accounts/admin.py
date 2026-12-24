from django.contrib import admin
from django.contrib.auth import get_user_model
from django.contrib.admin.sites import NotRegistered

User = get_user_model()

try:
    admin.site.unregister(User)
except NotRegistered:
    pass
