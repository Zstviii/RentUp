from django.contrib.auth import get_user_model
from django.db.models.signals import post_save
from django.dispatch import receiver

from apps.accounts.models import UserProfile


@receiver(post_save, sender=get_user_model())
def ensure_user_profile(sender, instance, created, raw=False, **kwargs):
    if raw:
        return
    if created:
        role = (
            UserProfile.Role.ADMINISTRATOR
            if instance.is_superuser
            else UserProfile.Role.MANAGER
            if instance.is_staff
            else UserProfile.Role.CUSTOMER
        )
        UserProfile.objects.get_or_create(user=instance, defaults={"role": role})
    else:
        UserProfile.objects.get_or_create(user=instance)
