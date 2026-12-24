"""Private convenience records; current permissions always determine display."""
from django.contrib.auth.models import User
from django.db import transaction
from django.utils import timezone
from .models import RecentDocument


@transaction.atomic
def record(user, document):
    User.objects.select_for_update().get(pk=user.pk)
    RecentDocument.objects.update_or_create(user=user, document=document, defaults={'opened_at':timezone.now()})
    stale = list(RecentDocument.objects.filter(user=user).order_by('-opened_at','-pk').values_list('pk', flat=True)[100:])
    if stale:RecentDocument.objects.filter(user=user, pk__in=stale).delete()
